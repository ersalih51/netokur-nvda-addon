# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA, Dosya Okur: reads a document into one or more MP3 files, as the
# NetOkur program does (DosyaOkuma.cs). Runs on its own thread with a voice of its own,
# so NVDA goes on speaking meanwhile.
#
# A file is written in pieces of a quarter of an hour, joined when the file is complete.
# After each piece (and on cancel) the place reached is saved in the add-on's veri\yarim
# folder, so a reading that stopped (cancelled, an error, the computer shut down) can go
# on from there; at most the piece being written is lost.

import ctypes
import datetime
import json
import os
import re
import threading

from . import ayarlar, belge as belgeModulu
from .katman import NkGeri, NkParca, _katmaniYukle, _Ses

YARIM = os.path.join(ayarlar.VERI, "yarim")
EN_UZUN_PARCA = 600
SESSIZLIK_ESIGI = 250  # samples quieter than this count as silence
KENAR = 10             # milliseconds of silence kept at each end of a sentence
KALITELER = (32, 48, 64, 96, 128)
VARSAYILAN_CUMLE_ARASI = 300
VARSAYILAN_PARAGRAF_ARASI = 600


class OkumaHatasi(Exception):
	pass


def _gecerliAd(ad):
	for c in '<>:"/\\|?*':
		ad = ad.replace(c, " ")
	return re.sub(r"\s+", " ", "".join(c for c in ad if ord(c) >= 32)).strip()


class Okuma:
	"""One reading. Set the fields, then baslat(); ilerleme(yuzde, metin) and
	bitti(dosyalar, hata, iptal) are called on the reading's thread."""

	def __init__(self):
		self.belge = None
		self.ses = None          # ayarlar.SesBilgisi
		self.hiz = 0             # -10..10
		self.duzey = 100
		self.perde = 50          # 0..100
		self.kalite = 64
		self.ekHiz = 100         # percent; independent of the screen reader's extra speed
		self.tiz = 0
		self.bas = 0
		self.yanki = 0
		self.cumleArasi = VARSAYILAN_CUMLE_ARASI
		self.paragrafArasi = VARSAYILAN_PARAGRAF_ARASI
		self.bolme = "yok"       # yok, sure, sayfa
		self.yer = "paragraf"    # paragraf, cumle, tam: where a split file ends
		self.bolmeDakika = 60
		self.bolmeSayfa = 10
		self.klasor = ""
		self.dosyaAdi = ""
		self.etiketle = True
		self.ilerleme = None
		self.bitti = None
		self._iptal = threading.Event()
		self._thread = None
		self.devam = None        # the saved state to go on from
		self._yazici = None      # the piece being written
		self._kesitYolu = None
		self._kesitOrnek = 0     # samples in that piece
		self._acik = None        # the file being written, under its final name
		self._kesitler = []      # its finished pieces
		self._acikOrnek = 0      # samples in those pieces
		self._silinecek = []     # joined pieces, removed once the state is saved
		self._kaydedilecek = False
		self._sira = 0
		self._basamak = 2
		self._okunan = 0
		self._yazilanSayfa = 0
		self._bolBekliyor = False
		self._konum = (0, 0, 0)  # page, paragraph, sentence of the next sentence to read
		self._olusan = []
		self._hz = 16000

	# --- the settings, for saving and going on ---

	AYAR_ALANLARI = (
		"hiz", "duzey", "perde", "kalite", "ekHiz", "tiz", "bas", "yanki", "cumleArasi", "paragrafArasi",
		"bolme", "yer", "bolmeDakika", "bolmeSayfa", "klasor", "dosyaAdi", "etiketle",
	)

	def ayarlariAl(self, baska):
		"""The same settings as another reading (for the next document of a queue)."""
		for a in self.AYAR_ALANLARI + ("ses",):
			setattr(self, a, getattr(baska, a))

	def baslat(self):
		self._thread = threading.Thread(target=self.calistir, name="NetOkur Dosya Okur", daemon=True)
		self._thread.start()

	def iptalEt(self):
		self._iptal.set()

	@property
	def calisiyor(self):
		return self._thread is not None and self._thread.is_alive()

	@property
	def surduruluyor(self):
		return self.devam is not None

	def olasiDosyalar(self):
		"""Names the files will get, to check for existing ones before starting."""
		liste = [os.path.join(self.klasor, self.dosyaAdi + ".mp3")]
		if self.bolme != "yok":
			liste.append(self._parcaYolu(1, 2, 0))
		return liste

	def _parcaYolu(self, numara, basamak, sayfa):
		"""'Kitap 03.mp3'; split by chapters with names (EPUB): 'Kitap 03 - Saatçinin Dükkânı.mp3'."""
		ad = "%s %0*d" % (self.dosyaAdi, basamak, numara)
		baslik = self.belge.baslik(sayfa) if self.bolme == "sayfa" else None
		if baslik and baslik.strip():
			baslik = _gecerliAd(baslik).rstrip(".")[:60].rstrip()
			if baslik:
				ad += " - " + baslik
		return os.path.join(self.klasor, ad + ".mp3")

	@staticmethod
	def _kesitYoluBul(dosya, numara):
		kok, _ = os.path.splitext(dosya)
		return "%s (yarım %d).mp3" % (kok, numara)

	@property
	def _sureSiniri(self):
		return self.bolmeDakika * 60 * self._hz

	@property
	def _ornekSayisi(self):
		"""Samples in the file being written."""
		return self._acikOrnek + (self._kesitOrnek if self._yazici else 0)

	# --- the reading ---

	def calistir(self):
		hata = None
		ses = None
		try:
			os.makedirs(self.klasor, exist_ok=True)
			toplam = max(1, self.belge.karakterSayisi)
			ses = self._sesiAc()
			self._kesitSiniri = 15 * 60 * self._hz
			if self.devam is not None:
				self._durumuYukle()
			else:
				if self.belge.yol:
					yarimKalaniSil(self.belge.yol)
				self._basamak = 3 if self._tahminiParcaSayisi(toplam) > 99 else 2
			ilkS, ilkP, ilkC = self._konum
			ilkOkunan, sonYuzde = self._okunan, -1
			baslangic = datetime.datetime.now()
			sayfalar = self.belge.sayfalar
			for s in range(ilkS, len(sayfalar)):
				if self._iptal.is_set():
					break
				if s > ilkS or self.devam is None:
					self._sayfaBasi(s)
				self._yazilanSayfa = s
				for p in range(ilkP if s == ilkS else 0, len(sayfalar[s])):
					if self._iptal.is_set():
						break
					cumleler = list(cumlelereBol(sayfalar[s][p]))
					for i in range(ilkC if s == ilkS and p == ilkP else 0, len(cumleler)):
						if self._iptal.is_set():
							break
						paragrafSonu = i + 1 == len(cumleler)
						self._yaz(self._kirp(self._seslendir(ses, cumleler[i])))
						self._yaz(self._sessizlik(max(0, (self.paragrafArasi if paragrafSonu else self.cumleArasi) - 2 * KENAR)))
						self._okunan += len(cumleler[i])
						if self.bolme == "sure" and self.yer != "tam" and self._acik and self._ornekSayisi >= self._sureSiniri:
							self._bolBekliyor = True
						cumleSonu = paragrafSonu or re.search(r"[.!?…]$", cumleler[i]) is not None
						if self._bolBekliyor and self._uygun(paragrafSonu, cumleSonu):
							self._kapat()
							self._bolBekliyor = False
						self._konum = (s, p, i + 1)
						if self._kaydedilecek or (self._yazici and self._kesitOrnek >= self._kesitSiniri):
							self._kaydet(toplam)
						yuzde = 100 * self._okunan // toplam
						if yuzde != sonYuzde and self.ilerleme:
							sonYuzde = yuzde
							self.ilerleme(min(99, yuzde), self._durum(yuzde, baslangic, self._okunan - ilkOkunan, toplam - self._okunan, s))
			if self._iptal.is_set():
				if self._okunan > 0:
					self._kaydet(toplam)
			else:
				self._kapat()
				# A split that produced a single file keeps the plain name.
				if len(self._olusan) == 1 and self.bolme != "yok":
					tek = os.path.join(self.klasor, self.dosyaAdi + ".mp3")
					os.replace(self._olusan[0], tek)
					self._olusan[0] = tek
				# The parts get their tags now that their number is known.
				if self.etiketle and self.bolme != "yok":
					for i, f in enumerate(self._olusan):
						etiketYaz(f, etiket(os.path.splitext(os.path.basename(f))[0], self.dosyaAdi, self.ses.ad, i + 1, len(self._olusan)))
				if self.belge.yol:
					_durumuSil(self.belge.yol)
				_sil(self._silinecek)
		except Exception as h:
			from logHandler import log

			log.error("NetOkur Dosya Okur: %s" % (self.belge.yol or self.belge.ad), exc_info=True)
			hata = str(h) or h.__class__.__name__
		finally:
			# An unfinished piece is not playable; it goes. The saved state points to the
			# end of the last finished one.
			if self._yazici:
				_katmaniYukle().nk_mp3_kapat(self._yazici)
				self._yazici = None
				try:
					os.remove(self._kesitYolu)
				except OSError:
					pass
			if ses is not None:
				ses.kapat()
		if self.bitti:
			self.bitti(list(self._olusan), hata, self._iptal.is_set() and hata is None)

	def _sesiAc(self):
		"""A voice of the reading's own: the screen reader's settings, with the reader's own
		extra speed, treble, bass and reverb."""
		ses = _Ses(self.ses)
		self.ayarlariUygula(ses)
		return ses

	def ayarlariUygula(self, ses):
		"""The reading's settings to an open voice (Dinle keeps its voice open)."""
		self._hz = ses.hz
		a = ayarlar.Ayarlar()
		for ad, deger in (("ekHiz", self.ekHiz), ("tiz", self.tiz), ("bas", self.bas), ("yanki", self.yanki)):
			a.koy(ad, deger)
		a.koy("ozel", 0, self.ses.kod)
		ses.ayarla(a)
		_katmaniYukle().nk_sozluk(ayarlar.SOZLUK)

	def ornek(self, metin):
		"""The text spoken with the reading's settings, for Dinle: (PCM, sample rate)."""
		ses = self._sesiAc()
		try:
			return self._kirp(self._seslendir(ses, metin)), self._hz
		finally:
			ses.kapat()

	def _seslendir(self, ses, metin):
		toplanan = bytearray()

		def geri(tur, veri, boy, baglam):
			if tur == 0 and boy > 0:
				toplanan.extend(ctypes.string_at(veri, boy))

		g = NkGeri(geri)
		parca = (NkParca * 1)(NkParca(metin, (self.perde - 50) // 5, 0, -1))
		_katmaniYukle().nk_konus(ses.tutamac, parca, 1, self.hiz, self.duzey, g, None)
		return bytes(toplanan)

	def _sayfaBasi(self, s):
		"""The start of a page: a split by pages may be due."""
		if self.bolme != "sayfa":
			return
		# A page that never ended its first paragraph (a table, say) does not carry the
		# split any further: the file ends where the next page begins.
		if self._bolBekliyor:
			self._kapat()
			self._bolBekliyor = False
		if s > 0 and s % max(1, self.bolmeSayfa) == 0 and self._acik:
			# A sentence that runs on from the previous page is finished first.
			if self.yer == "tam" or self._sayfaCumleyleBitiyor(s - 1):
				self._kapat()
			else:
				self._bolBekliyor = True

	def _yaz(self, pcm):
		"""Writes audio to the current file, opening one when needed. With a split at the
		exact time the audio is cut where the time is reached; the rest goes to the next file."""
		konum = 0
		k = _katmaniYukle()
		while konum < len(pcm):
			if self._acik is None:
				if self.bolme == "yok":
					self._acik = os.path.join(self.klasor, self.dosyaAdi + ".mp3")
				else:
					self._sira += 1
					self._acik = self._parcaYolu(self._sira, self._basamak, self._yazilanSayfa)
			if self._yazici is None:
				self._kesitYolu = self._kesitYoluBul(self._acik, len(self._kesitler) + 1)
				if os.path.exists(self._kesitYolu):
					os.remove(self._kesitYolu)
				self._yazici = k.nk_mp3_ac(self._kesitYolu, self.kalite, self._hz)
				if not self._yazici:
					raise OkumaHatasi("MP3 dosyası oluşturulamadı: %s" % self._kesitYolu)
				self._kesitOrnek = 0
			adet = len(pcm) - konum
			tam = self.bolme == "sure" and self.yer == "tam"
			if tam:
				adet = min(adet, (self._sureSiniri - self._ornekSayisi) * 2)
			if adet > 0:
				hr = k.nk_mp3_yaz(self._yazici, pcm[konum: konum + adet], adet)
				if hr < 0:
					raise OkumaHatasi("MP3 dosyasına yazılamadı (0x%08X)." % (hr & 0xFFFFFFFF))
				self._kesitOrnek += adet // 2
				konum += adet
			if tam and self._ornekSayisi >= self._sureSiniri:
				self._kapat()

	def _uygun(self, paragrafSonu, cumleSonu):
		"""Whether a due split may happen here. Text without sentence ends (a table, a
		list) would let a file grow without end, so when the time is passed by more than
		a tenth the next sentence end will do, and past a quarter any pause."""
		if self.yer == "tam" or paragrafSonu:
			return True
		asim = self._ornekSayisi - self._sureSiniri if self.bolme == "sure" and self._acik else 0
		if asim > self._sureSiniri // 4:
			return True
		return cumleSonu and (self.yer == "cumle" or asim > self._sureSiniri // 10)

	def _kirp(self, pcm):
		"""The voice's own silence before and after a sentence is cut down to a few
		milliseconds, so the pause between sentences is exactly the one chosen."""
		o = memoryview(pcm[: len(pcm) // 2 * 2]).cast("h")
		n = len(o)
		ilk = 0
		while ilk < n and -SESSIZLIK_ESIGI <= o[ilk] <= SESSIZLIK_ESIGI:
			ilk += 1
		if ilk >= n:
			return b""
		son = n - 1
		while son > ilk and -SESSIZLIK_ESIGI <= o[son] <= SESSIZLIK_ESIGI:
			son -= 1
		kenar = self._hz * KENAR // 1000
		ilk = max(0, ilk - kenar)
		son = min(n - 1, son + kenar)
		return pcm[ilk * 2: (son + 1) * 2]

	def _sessizlik(self, milisaniye):
		return bytes(self._hz * milisaniye // 1000 * 2)

	def _sayfaCumleyleBitiyor(self, sayfa):
		p = self.belge.sayfalar[sayfa]
		return not p or re.search(r"[.!?…:;\"'»)\]]$", p[-1]) is not None

	def _kesitKapat(self):
		if self._yazici is None:
			return
		k = _katmaniYukle()
		hr = k.nk_mp3_bitir(self._yazici)
		k.nk_mp3_kapat(self._yazici)
		self._yazici = None
		if hr < 0:
			raise OkumaHatasi("MP3 dosyası tamamlanamadı (0x%08X)." % (hr & 0xFFFFFFFF))
		self._acikOrnek += self._kesitOrnek
		self._kesitOrnek = 0
		self._kesitler.append(self._kesitYolu)
		self._kesitYolu = None

	def _kapat(self):
		"""The file being written is complete: its pieces are joined under its name."""
		self._kesitKapat()
		if self._acik is None:
			return
		if self._kesitler:
			e = etiket(self.dosyaAdi, self.dosyaAdi, self.ses.ad, 1, 1) if self.etiketle and self.bolme == "yok" else None
			birlestir(self._kesitler, self._acik, e)
			self._olusan.append(self._acik)
			self._silinecek.extend(self._kesitler)
		self._kesitler = []
		self._acikOrnek = 0
		self._acik = None
		self._kaydedilecek = True

	# --- the saved state ---

	def _kaydet(self, toplam):
		"""Saves the place reached, at the end of a sentence: the piece being written is
		finished first so that everything saved is on disk."""
		self._kesitKapat()
		self._kaydedilecek = False
		# A text without a file (the clipboard) cannot be gone on with later.
		if not self.belge.yol:
			_sil(self._silinecek)
			return
		d = {a: getattr(self, a) for a in self.AYAR_ALANLARI}
		d.update(
			belge=self.belge.yol,
			belgeKimligi=belgeModulu.dosyaKimligi(self.belge.yol),
			tarih=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
			yuzde=min(99, 100 * self._okunan // toplam),
			sesKodu=self.ses.kod,
			basamak=self._basamak,
			sira=self._sira,
			okunan=self._okunan,
			bolBekliyor=self._bolBekliyor,
			konum=list(self._konum),
			olusan=self._olusan,
			acik=self._acik or "",
			kesitler=self._kesitler,
			acikOrnek=self._acikOrnek,
		)
		os.makedirs(YARIM, exist_ok=True)
		yol = _durumYolu(self.belge.yol)
		with open(yol + ".yeni", "w", encoding="utf-8") as f:
			json.dump(d, f, ensure_ascii=False, indent=1)
		os.replace(yol + ".yeni", yol)
		_sil(self._silinecek)

	def _durumuYukle(self):
		d = self.devam
		self._basamak = d["basamak"]
		self._sira = d["sira"]
		self._okunan = d["okunan"]
		self._bolBekliyor = d["bolBekliyor"]
		self._konum = tuple(d["konum"])
		self._olusan = list(d["olusan"])
		self._acik = d["acik"] or None
		self._kesitler = list(d["kesitler"])
		self._acikOrnek = d["acikOrnek"]
		eksik = next((f for f in self._olusan + self._kesitler if not os.path.isfile(f)), None)
		if eksik or self._konum[0] > len(self.belge.sayfalar):
			_durumuSil(self.belge.yol)
			self._olusan = []
			raise OkumaHatasi(
				("%s bulunamadı" % os.path.basename(eksik) if eksik else "Belge değişmiş")
				+ "; yarım kalan okuma sürdürülemiyor. Belgeyi baştan okutun."
			)

	def _durum(self, yuzde, baslangic, buOturumda, kalanKarakter, sayfa):
		metin = "Yüzde %d tamamlandı" % yuzde
		if self.belge.bolumlu:
			metin += ", %s %d / %d" % (self.belge.bolumAdi, sayfa + 1, len(self.belge.sayfalar))
		# The estimate needs a little of the reading done in this session.
		gecen = (datetime.datetime.now() - baslangic).total_seconds()
		if buOturumda > 0 and gecen >= 20:
			metin += ", kalan süre yaklaşık " + sureMetni(gecen * kalanKarakter / buOturumda)
		return metin + "."

	def _tahminiParcaSayisi(self, karakter):
		# About 14 characters per second at normal speed.
		if self.bolme == "sayfa":
			return (len(self.belge.sayfalar) + self.bolmeSayfa - 1) // max(1, self.bolmeSayfa)
		if self.bolme == "sure":
			return int(karakter / 14.0 / 60 / max(1, self.bolmeDakika)) + 1
		return 1


class Kuyruk:
	"""Several documents read into MP3 files one after another, each under its own name
	(OkumaKuyrugu.cs). A document whose reading stopped before can go on from there.
	ilerleme(yuzde, metin) gives the percent of the whole queue; bitti(dosyalar, hatalar,
	iptal) the files written and the documents that could not be read."""

	def __init__(self, belgeler, ornek, sesler, surdur=False, baslikAtla=True):
		self.belgeler = list(belgeler)
		self.ornek = ornek    # an Okuma with the settings; folder from it, name from each document
		self.sesler = sesler  # for going on with a stopped reading in its own voice
		self.surdur = surdur
		self.baslikAtla = baslikAtla  # PDF: the header and page numbers of every page are left out
		self.ilerleme = None
		self.bitti = None
		self._iptal = threading.Event()
		self._okuma = None
		self._thread = None

	def baslat(self):
		self._thread = threading.Thread(target=self._calis, name="NetOkur Dosya Okur kuyruğu", daemon=True)
		self._thread.start()

	def iptalEt(self):
		self._iptal.set()
		o = self._okuma
		if o is not None:
			o.iptalEt()

	@property
	def calisiyor(self):
		return self._thread is not None and self._thread.is_alive()

	surduruluyor = False

	def _calis(self):
		dosyalar, hatalar = [], []
		n = len(self.belgeler)
		for i, yol in enumerate(self.belgeler):
			if self._iptal.is_set():
				break
			ad = os.path.basename(yol)
			onEk = "Belge %d / %d, %s: " % (i + 1, n, ad) if n > 1 else ""
			if self.ilerleme:
				self.ilerleme(100 * i // n, onEk + "açılıyor.")
			try:
				b = belgeModulu.ac(
					yol, self.baslikAtla, lambda m, i=i, onEk=onEk: self.ilerleme and self.ilerleme(100 * i // n, onEk + m)
				)
				if b.karakterSayisi == 0:
					hatalar.append(ad + ": okunacak metin bulunamadı")
					continue
				o = surdurulecek(b, self.sesler) if self.surdur else None
				if o is None:
					o = Okuma()
					o.ayarlariAl(self.ornek)
					o.belge = b
					o.dosyaAdi = _gecerliAd(b.ad)
					# No folder chosen: the MP3 goes next to its document.
					o.klasor = self.ornek.klasor or os.path.dirname(yol)
				sonuc = {}

				def ilerleme(yuzde, metin, i=i, onEk=onEk):
					if self.ilerleme:
						self.ilerleme((100 * i + yuzde) // n, onEk + metin)

				def bitti(olusan, h, iptal):
					dosyalar.extend(olusan)
					sonuc["hata"] = h

				o.ilerleme, o.bitti = ilerleme, bitti
				self._okuma = o
				if self._iptal.is_set():
					break
				o.calistir()
				self._okuma = None
				if sonuc.get("hata"):
					hatalar.append("%s: %s" % (ad, sonuc["hata"]))
			except Exception as h:
				from logHandler import log

				log.error("NetOkur Dosya Okur: %s" % yol, exc_info=True)
				hatalar.append("%s: %s" % (ad, str(h) or h.__class__.__name__))
		if self.bitti:
			self.bitti(dosyalar, hatalar, self._iptal.is_set())


def sureMetni(saniye):
	if saniye < 60:
		return "%d saniye" % max(1, int(saniye))
	if saniye < 3600:
		return "%d dakika" % int(saniye // 60)
	return "%d saat %d dakika" % (int(saniye // 3600), int(saniye % 3600 // 60))


def cumlelereBol(paragraf):
	"""The sentences of a paragraph, each spoken on its own so that a file can end after
	any of them. A sentence that is too long is cut at a comma or a space."""
	for cumle in re.split(r"(?<=[.!?…])\s+", paragraf):
		cumle = cumle.strip()
		while len(cumle) > EN_UZUN_PARCA:
			kes = cumle.rfind(", ", 0, EN_UZUN_PARCA + 1)
			if kes < EN_UZUN_PARCA // 3:
				kes = cumle.rfind(" ", 0, EN_UZUN_PARCA + 1)
			if kes <= 0:
				kes = EN_UZUN_PARCA
			yield cumle[: kes + 1].strip()
			cumle = cumle[kes + 1:].strip()
		if cumle:
			yield cumle


# --- Readings that stopped before the end ---


def _durumYolu(belgeYolu):
	return os.path.join(YARIM, belgeModulu.kayitAdi(belgeYolu) + ".json")


def _durumuSil(belgeYolu):
	try:
		os.remove(_durumYolu(belgeYolu))
	except OSError:
		pass
	try:
		os.rmdir(YARIM)
	except OSError:
		pass


def durumuOku(belgeYolu):
	"""The saved state of the document, or None when there is none (or the document has changed)."""
	try:
		with open(_durumYolu(belgeYolu), encoding="utf-8") as f:
			d = json.load(f)
	except (OSError, ValueError):
		return None
	if not os.path.isfile(belgeYolu) or d.get("belgeKimligi") != belgeModulu.dosyaKimligi(belgeYolu):
		_yarimKalaniSil(belgeYolu, d)
		return None
	return d


def yarimKaldi(belgeYolu):
	return durumuOku(belgeYolu) is not None


def yarimOzeti(belgeYolu):
	"""'yüzde 42 okunmuşken, 25.11.2026 14:30 tarihinde' and the files already complete."""
	d = durumuOku(belgeYolu)
	if d is None:
		return None
	try:
		t = datetime.datetime.strptime(d["tarih"], "%Y-%m-%d %H:%M").strftime("%d.%m.%Y %H:%M")
	except (KeyError, ValueError):
		t = d.get("tarih", "")
	metin = "yüzde %s okunmuşken, %s tarihinde" % (d.get("yuzde"), t)
	if d.get("olusan"):
		metin += "; tamamlanan %d dosya klasörde duruyor" % len(d["olusan"])
	return metin


def yarimKalaniSil(belgeYolu):
	"""Removes the saved state and the pieces of the unfinished file (not the files already complete)."""
	d = None
	try:
		with open(_durumYolu(belgeYolu), encoding="utf-8") as f:
			d = json.load(f)
	except (OSError, ValueError):
		pass
	_yarimKalaniSil(belgeYolu, d)


def _yarimKalaniSil(belgeYolu, d):
	if d:
		kesit = list(d.get("kesitler") or [])
		# The piece that was being written when the computer stopped.
		if d.get("acik"):
			kesit.append(Okuma._kesitYoluBul(d["acik"], len(kesit) + 1))
		_sil(kesit)
	_durumuSil(belgeYolu)


def surdurulecek(belge, sesler):
	"""A reading set up to go on from where the document's reading stopped, with the
	settings it had; None when there is nothing to go on with."""
	d = durumuOku(belge.yol)
	if d is None:
		return None
	try:
		o = Okuma()
		o.belge = belge
		for a in Okuma.AYAR_ALANLARI:
			setattr(o, a, d[a])
		o.ses = sesler[d["sesKodu"]]
		o.devam = d
		return o
	except (KeyError, TypeError):
		# A state from another version, or of a voice no longer installed: start over.
		_yarimKalaniSil(belge.yol, d)
		return None


def _sil(dosyalar):
	for f in dosyalar:
		try:
			os.remove(f)
		except OSError:
			pass
	dosyalar.clear()


# --- MP3 tags and joining (Mp3Etiket.cs) ---


def _etiketBoyu(f):
	"""Length of the ID3v2 tag at the start of the file, 0 when there is none."""
	b = f.read(10)
	f.seek(0)
	if len(b) < 10 or b[:3] != b"ID3":
		return 0
	boy = (b[6] & 0x7F) << 21 | (b[7] & 0x7F) << 14 | (b[8] & 0x7F) << 7 | (b[9] & 0x7F)
	return 10 + boy + (10 if b[5] & 0x10 else 0)


def _cerceve(kimlik, metin):
	# A text frame in UTF-16 with a byte order mark (encoding 1), as ID3v2.3 wants.
	govde = b"\x01" + "﻿".encode("utf-16-le") + metin.encode("utf-16-le")
	return kimlik.encode("ascii") + len(govde).to_bytes(4, "big") + b"\0\0" + govde


def etiket(baslik, kitap, okuyan, parca, toplam):
	"""ID3v2.3 tags (title, book, reader, track number, genre), so phones and players
	show a book under its name and in order."""
	govde = b""
	for kimlik, metin in (("TIT2", baslik), ("TALB", kitap), ("TPE1", okuyan)):
		if metin:
			govde += _cerceve(kimlik, metin)
	if toplam > 1:
		govde += _cerceve("TRCK", "%d/%d" % (parca, toplam))
	govde += _cerceve("TCON", "Sesli kitap")
	n = len(govde)
	return b"ID3\x03\x00\x00" + bytes((n >> 21 & 0x7F, n >> 14 & 0x7F, n >> 7 & 0x7F, n & 0x7F)) + govde


def _sesiKopyala(yol, hedef):
	with open(yol, "rb") as k:
		k.seek(_etiketBoyu(k))
		while True:
			b = k.read(1 << 20)
			if not b:
				break
			hedef.write(b)


def etiketYaz(yol, e):
	"""Puts the tag at the start of the file in place of the one the encoder wrote."""
	gecici = yol + ".etiket"
	with open(gecici, "wb") as f:
		f.write(e)
		_sesiKopyala(yol, f)
	os.replace(gecici, yol)


def birlestir(parcalar, hedef, e):
	"""Joins MP3 files into one: the tag (if any), then the audio of each file without its
	own tag. The encoder writes frames of a constant bit rate, which simply follow each other."""
	gecici = hedef + ".birlesiyor"
	with open(gecici, "wb") as f:
		if e:
			f.write(e)
		for p in parcalar:
			_sesiKopyala(p, f)
	os.replace(gecici, hedef)
