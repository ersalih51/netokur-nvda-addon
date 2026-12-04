# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the Dinle window of the NetOkur menu, as the Dinle tab of the NetOkur
# program. A document is listened to sentence by sentence with the voice and settings of
# Dosya Okur, through a voice and a player of its own: NVDA's own speech does not cut it.
#
# In the reading area NVDA itself takes the listening keys (an overlay class, see
# DinleAlani), so it does not also read the line an arrow key would move to:
#   Space or Enter       read / pause
#   Left, Right          previous, next sentence
#   Up, Down             previous, next paragraph
#   Page Up, Page Down   previous, next page (ten paragraphs without pages)
#   Ctrl+Home, Ctrl+End  start, last sentence
#   Ctrl+I               says where the reading is
#   Ctrl+Up, Ctrl+Down   faster, slower
#   Ctrl+B               adds or removes a bookmark here; B, Shift+B next, previous bookmark
#   Escape               pauses while reading
# The place reached and the bookmarks are kept for each document in the add-on's
# veri\dinle folder, and offered the next time.

import datetime
import threading

import api
import config
import nvwave
import ui
import wx
from gui import guiHelper
from logHandler import log
from NVDAObjects import NVDAObject

from synthDrivers.netokur import ayarlar, belge as belgeModulu, dinleme
from synthDrivers.netokur.katman import _katmaniYukle, _Ses

from .dosyaOkur import GeriSayim, gucIslemi
from .ortak import SayiKutusu, _hata, _sayi, _sor

UYKU_DAKIKALARI = (0, 10, 15, 20, 30, 45, 60, 90, 120)
UYKU_ISLEMLERI = (
	("yok", "Okumayı durdur"),
	("uyku", "Okumayı durdur ve bilgisayarı uyku moduna al"),
	("kapat", "Okumayı durdur ve bilgisayarı kapat"),
)
BOS, OKUYOR, DURAKLATILDI, TEK = range(4)


class Okuyucu:
	"""The voice and the player of Dinle, and the thread that reads with them. Every call is
	made on NVDA's main thread; the reading thread reports back with wx.CallAfter."""

	def __init__(self, pencere):
		self.pencere = pencere
		self._sesler = {}  # voice code -> an open _Ses, kept while the window is open
		self._oynatici = None
		self._bicim = None
		self._thread = None
		self._iptal = threading.Event()
		self._konusan = None

	def baslat(self, sira, kip, onEk=(), ayar=None):
		"""kip: 'surekli' reads on from sira, 'tek' says only sentence sira, 'yalniz' only onEk.
		onEk: what is said first (a message), with the same voice."""
		self.dur()
		self._iptal = threading.Event()
		self._thread = threading.Thread(
			target=self._calis, args=(sira, kip, list(onEk), ayar, self._iptal), name="NetOkur Dinle", daemon=True
		)
		self._thread.start()

	def duraklat(self, evet):
		if self._oynatici is not None:
			self._oynatici.pause(evet)

	def dur(self):
		self._iptal.set()
		ses = self._konusan
		if ses is not None and ses.tutamac:
			_katmaniYukle().nk_durdur(ses.tutamac)
		if self._oynatici is not None:
			self._oynatici.pause(False)
			self._oynatici.stop()
		if self._thread is not None:
			self._thread.join(3)
			self._thread = None

	def kapat(self):
		self.dur()
		if self._oynatici is not None:
			self._oynatici.close()
			self._oynatici = None
		for s in self._sesler.values():
			s.kapat()
		self._sesler.clear()

	def _ses(self, o):
		ses = self._sesler.get(o.ses.kod)
		if ses is None:
			ses = self._sesler[o.ses.kod] = _Ses(o.ses)
		o.ayarlariUygula(ses)
		if self._oynatici is None or self._bicim != (ses.kanal, ses.hz, ses.bit):
			if self._oynatici is not None:
				self._oynatici.close()
			self._oynatici = nvwave.WavePlayer(
				channels=ses.kanal, samplesPerSec=ses.hz, bitsPerSample=ses.bit, outputDevice=config.conf["audio"]["outputDevice"]
			)
			self._bicim = (ses.kanal, ses.hz, ses.bit)
		return ses

	def _cal(self, pcm, iptal):
		"""Plays and waits until it is heard; False when stopped meanwhile."""
		if iptal.is_set():
			return False
		if pcm:
			self._oynatici.feed(pcm)
			self._oynatici.idle()
		return not iptal.is_set()

	def _calis(self, sira, kip, onEk, o, iptal):
		p = self.pencere
		try:
			ses = self._ses(o)
			self._konusan = ses
			for metin in onEk:
				if not self._cal(o._kirp(o._seslendir(ses, metin)), iptal):
					return
			if kip == "yalniz":
				wx.CallAfter(p._sustu, "tek")
				return
			d = p.dinleme
			i = sira
			while True:
				if iptal.is_set():
					return
				wx.CallAfter(p._cumleBasladi, i)
				pcm = o._kirp(o._seslendir(ses, d.cumleler[i]))
				if kip == "surekli":
					# The pause after the sentence is part of what is played.
					pcm += o._sessizlik(o.paragrafArasi if d.paragrafSonu(i) else o.cumleArasi)
				if not self._cal(pcm, iptal):
					return
				if kip != "surekli":
					wx.CallAfter(p._sustu, "tek")
					return
				if p.uykuDoldu(i + 1):
					wx.CallAfter(p._uykuBitir)
					return
				if i + 1 >= len(d):
					# Nothing is said at the end: in the reading voice it would sound like part of the text.
					wx.CallAfter(p._sustu, "son")
					return
				i += 1
				# A minute before the sleep timer runs out it is said once, between two sentences.
				if p.uyariZamani():
					if not self._cal(o._kirp(o._seslendir(ses, "Bir dakika sonra okuma duracak.")), iptal):
						return
		except Exception:
			log.error("NetOkur Dinle: okunamadı", exc_info=True)
			wx.CallAfter(p._sustu, "hata")
		finally:
			self._konusan = None


class DinleAlani(NVDAObject):
	"""The reading area: NVDA takes the listening keys here, before the edit box would."""

	pencere = None

	def _cagir(self, ad, *args):
		p = DinleAlani.pencere
		if p:
			wx.CallAfter(getattr(p, ad), *args)

	def script_okuDuraklat(self, gesture):
		self._cagir("okuDuraklat")

	def script_kacis(self, gesture):
		p = DinleAlani.pencere
		if p and p.durum == OKUYOR:
			wx.CallAfter(p.okuDuraklat)
		else:
			gesture.send()  # the window closes as usual

	def script_sonrakiCumle(self, gesture):
		self._cagir("git", "cumle", 1)

	def script_oncekiCumle(self, gesture):
		self._cagir("git", "cumle", -1)

	def script_sonrakiParagraf(self, gesture):
		self._cagir("git", "paragraf", 1)

	def script_oncekiParagraf(self, gesture):
		self._cagir("git", "paragraf", -1)

	def script_sonrakiSayfa(self, gesture):
		self._cagir("git", "sayfa", 1)

	def script_oncekiSayfa(self, gesture):
		self._cagir("git", "sayfa", -1)

	def script_bas(self, gesture):
		self._cagir("git", "bas", 0)

	def script_son(self, gesture):
		self._cagir("git", "son", 0)

	def script_konum(self, gesture):
		self._cagir("konumuSoyle")

	def script_hizli(self, gesture):
		self._cagir("hizDegistir", 1)

	def script_yavas(self, gesture):
		self._cagir("hizDegistir", -1)

	def script_yerImi(self, gesture):
		self._cagir("yerImiEkleKaldir")

	def script_sonrakiYerImi(self, gesture):
		self._cagir("yerImineGit", 1)

	def script_oncekiYerImi(self, gesture):
		self._cagir("yerImineGit", -1)

	__gestures = {
		"kb:space": "okuDuraklat",
		"kb:enter": "okuDuraklat",
		"kb:escape": "kacis",
		"kb:rightArrow": "sonrakiCumle",
		"kb:leftArrow": "oncekiCumle",
		"kb:downArrow": "sonrakiParagraf",
		"kb:upArrow": "oncekiParagraf",
		"kb:pageDown": "sonrakiSayfa",
		"kb:pageUp": "oncekiSayfa",
		"kb:control+home": "bas",
		"kb:control+end": "son",
		"kb:control+i": "konum",
		"kb:control+upArrow": "hizli",
		"kb:control+downArrow": "yavas",
		"kb:control+b": "yerImi",
		"kb:b": "sonrakiYerImi",
		"kb:shift+b": "oncekiYerImi",
	}


class YerImiPenceresi(wx.Dialog):
	"""The bookmarks of the document: Enter goes to one, Delete removes it."""

	def __init__(self, ust, imler):
		super().__init__(ust, title="Yer imleri")
		self.imler = list(imler)  # (sentence number, text)
		self.secilen = None
		ana = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.liste = y.addLabeledControl("Yer imleri:", wx.ListBox, choices=[m for _, m in self.imler], size=(520, 220))
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		git = dugmeler.addButton(self, id=wx.ID_OK, label="Git")
		sil = dugmeler.addButton(self, label="Sil")
		dugmeler.addButton(self, id=wx.ID_CANCEL, label="Kapat")
		y.addItem(dugmeler)
		ana.Add(y.sizer, flag=wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		ana.Fit(self)
		self.CentreOnParent()
		git.SetDefault()
		git.Bind(wx.EVT_BUTTON, self.git)
		sil.Bind(wx.EVT_BUTTON, lambda o: self.sil())
		self.liste.Bind(wx.EVT_KEY_DOWN, self._tus)
		if self.imler:
			self.liste.SetSelection(0)
		self.liste.SetFocus()
		if not self.imler:
			wx.CallLater(300, ui.message, "Bu belgede yer imi yok. Okuma alanında Ctrl+B ile ekleyebilirsiniz.")

	def _tus(self, olay):
		if olay.GetKeyCode() in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE):
			self.sil()
			return
		olay.Skip()

	@property
	def kalanlar(self):
		return [i for i, _ in self.imler]

	def git(self, olay):
		i = self.liste.GetSelection()
		if 0 <= i < len(self.imler):
			self.secilen = self.imler[i][0]
			self.EndModal(wx.ID_OK)

	def sil(self):
		i = self.liste.GetSelection()
		if not 0 <= i < len(self.imler):
			return
		del self.imler[i]
		self.liste.Delete(i)
		if self.imler:
			self.liste.SetSelection(min(i, len(self.imler) - 1))
		ui.message("Yer imi silindi" + ("." if self.imler else ", başka yer imi yok."))


class DinlePenceresi(wx.Dialog):
	def __init__(self, ust, dosyaOkurAyari, dosyaOkurBelgesi=None):
		"""dosyaOkurAyari(): an Okuma with Dosya Okur's settings (voice, level, pitch, pauses)."""
		super().__init__(ust, title="NetOkur Dinle")
		self.dosyaOkurAyari = dosyaOkurAyari
		self.dinleme = None
		self.sira = 0
		self.durum = BOS
		self.okuyucu = Okuyucu(self)
		self.uykuSonu = None   # the sleep timer runs out then
		self.uykuSayfa = -1    # or when the reading leaves this page
		self._uyariVerildi = False
		a = ayarlar.Ayarlar()

		ana = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.dosya = y.addLabeledControl("Belge:", wx.TextCtrl, style=wx.TE_READONLY, size=(420, -1))
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		secD = dugmeler.addButton(self, label="Belge seç...")
		panoD = dugmeler.addButton(self, label="Panodaki metni dinle")
		y.addItem(dugmeler)
		self.belgeBilgisi = y.addItem(wx.StaticText(self, label="Dinlemek istediğiniz belgeyi seçin."))
		self.alan = y.addLabeledControl("Okuma alanı:", wx.TextCtrl, style=wx.TE_READONLY | wx.TE_MULTILINE, size=(480, 90))
		self.konum = y.addItem(wx.StaticText(self, label=""))
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.okuD = dugmeler.addButton(self, label="Oku")
		konumD = dugmeler.addButton(self, label="Konumu söyle")
		yerImleriD = dugmeler.addButton(self, label="Yer imleri...")
		y.addItem(dugmeler)
		# The listening speed is this window's own; the other settings come from Dosya Okur.
		self.hiz = _sayi(y, "Dinleme hızı (-10 ile 10 arası):", -10, 10, a.dosyaOkur("dinleHiz", a.dosyaOkur("hiz", 0)))
		self.uykuSure = y.addLabeledControl(
			"Uyku zamanlayıcısı:", wx.Choice,
			choices=["Kapalı" if d == 0 else "%d dakika sonra" % d for d in UYKU_DAKIKALARI] + ["Bu sayfanın sonunda"],
		)
		self.uykuSure.SetSelection(0)
		self.uykuIslem = y.addLabeledControl("Süre dolunca:", wx.Choice, choices=[x[1] for x in UYKU_ISLEMLERI])
		self.uykuIslem.SetSelection(0)
		self.duraklat = y.addItem(wx.CheckBox(self, label="Başka pencereye geçince okumayı duraklat"))
		self.duraklat.SetValue(a.dosyaOkur("dinleDuraklat", True))
		ana.Add(y.sizer, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		ana.Add(self.CreateButtonSizer(wx.CLOSE), flag=wx.ALIGN_RIGHT | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		ana.Fit(self)
		self.CentreOnScreen()
		self.SetEscapeId(wx.ID_CLOSE)

		DinleAlani.pencere = self
		self.alanHwnd = self.alan.GetHandle()
		self.uykuSaati = wx.Timer(self)
		self.Bind(wx.EVT_TIMER, lambda o: self._uykuDenetle(), self.uykuSaati)
		secD.Bind(wx.EVT_BUTTON, lambda o: self.belgeSec())
		panoD.Bind(wx.EVT_BUTTON, lambda o: self.panodanDinle())
		self.okuD.Bind(wx.EVT_BUTTON, lambda o: self.okuDuraklat())
		konumD.Bind(wx.EVT_BUTTON, lambda o: self.konumuSoyle())
		yerImleriD.Bind(wx.EVT_BUTTON, lambda o: self.yerImleriPenceresi())
		self.hiz.Bind(wx.EVT_SPINCTRL, lambda o: self._hizKaydet())
		self.uykuSure.Bind(wx.EVT_CHOICE, lambda o: self._uykuKur())
		self.Bind(wx.EVT_BUTTON, lambda o: self.kapat(), id=wx.ID_CLOSE)
		self.Bind(wx.EVT_CLOSE, lambda o: self.kapat())
		self.Bind(wx.EVT_CHAR_HOOK, self._tus)
		self.Bind(wx.EVT_ACTIVATE, self._etkinlikDegisti)
		self.duraklat.Bind(wx.EVT_CHECKBOX, lambda o: self._duraklatKaydet())
		self._etkinlik()
		secD.SetFocus()
		if dosyaOkurBelgesi is not None and dosyaOkurBelgesi.yol and dosyaOkurBelgesi.karakterSayisi:
			wx.CallAfter(self._yukle, dosyaOkurBelgesi)

	def _etkinlikDegisti(self, olay):
		# Another window in front: the reading pauses there and waits; Space goes on.
		olay.Skip()
		if not olay.GetActive() and self.duraklat.GetValue() and self.durum == OKUYOR:
			self.okuDuraklat()

	def _duraklatKaydet(self):
		a = ayarlar.Ayarlar()
		a.dosyaOkurKoy("dinleDuraklat", self.duraklat.GetValue())
		try:
			a.kaydet()
		except OSError:
			log.error("NetOkur: Dinle ayarı kaydedilemedi", exc_info=True)

	def _tus(self, olay):
		# The number box's Page Up, Page Down, Home and End (see SayiKutusu).
		odak = wx.Window.FindFocus()
		if isinstance(odak, SayiKutusu) and not olay.HasAnyModifiers() and odak.tus(olay.GetKeyCode()):
			return
		olay.Skip()

	# --- the document ---

	def belgeSec(self):
		with wx.FileDialog(self, "Dinlenecek belgeyi seçin", wildcard=belgeModulu.SUZGEC, style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yol = d.GetPath()
		self.belgeAc(yol)

	def belgeAc(self, yol):
		self.durdur()
		self.dosya.SetValue(yol)
		self._bilgi("Belge açılıyor...")
		atla = ayarlar.Ayarlar().dosyaOkur("baslikAtla", True)

		def ac():
			try:
				sonuc, hata = belgeModulu.ac(yol, atla, lambda m: wx.CallAfter(self._bilgi, m)), None
			except Exception as h:
				log.error("NetOkur Dinle: belge açılamadı: %s" % yol, exc_info=True)
				sonuc, hata = None, str(h) or h.__class__.__name__
			wx.CallAfter(self._acildi, sonuc, hata)

		threading.Thread(target=ac, name="NetOkur Dinle belge açma", daemon=True).start()

	def _acildi(self, b, hata):
		if not self:
			return
		if hata:
			self._bilgi("Belge açılamadı: " + hata)
			_hata(self, "Belge açılamadı: " + hata)
			return
		self._yukle(b)

	def panodanDinle(self):
		"""The text copied to the clipboard is read at once; the reading area takes the keys."""
		try:
			metin = api.getClipData()
		except Exception:
			metin = None
		if not metin or not metin.strip():
			_hata(self, "Panoda metin yok. Dinlemek istediğiniz metni seçip Ctrl+C ile kopyalayın, sonra yeniden deneyin.")
			return
		self._yukle(belgeModulu.metinden(metin, "Panodaki metin " + datetime.datetime.now().strftime("%Y-%m-%d %H.%M")))
		if self.dinleme and len(self.dinleme):
			self.okuDuraklat()

	def _yukle(self, b):
		self.durdur()
		self.dinleme = dinleme.Dinleme(b)
		self.dosya.SetValue(b.yol or "Panodaki metin")
		self.sira = 0
		d = self.dinleme
		if not len(d):
			self._bilgi("Belge açıldı ama içinde okunacak metin bulunamadı.", duyur=True)
		else:
			metin = "Belge açıldı. " + ("%d %s, " % (len(b.sayfalar), b.bolumAdi) if b.bolumlu else "")
			self._bilgi(metin + "{:,} cümle.".format(len(d)).replace(",", "."), duyur=True)
			kalinan = d.kalinanYer()
			if kalinan and _sor(
				self,
				"Bu belgeyi daha önce dinlemiştiniz (%s). Kaldığınız yerden devam edilsin mi?\n\nHayır derseniz baştan başlar."
				% d.konumMetni(kalinan),
			):
				self.sira = kalinan
			elif kalinan:
				d.kalinanYeriSil()
		self._goster()
		self._etkinlik()
		self.alan.SetFocus()

	def _bilgi(self, metin, duyur=False):
		if not self:
			return
		self.belgeBilgisi.SetLabel(metin)
		self.Layout()
		if duyur:
			ui.message(metin)

	def _goster(self):
		d = self.dinleme
		if d and len(d):
			self.alan.ChangeValue(d.cumleler[self.sira])
			self.konum.SetLabel("Konum: %s, cümle %d / %d." % (d.konumMetni(self.sira), self.sira + 1, len(d)))
		else:
			self.alan.ChangeValue("")
			self.konum.SetLabel("")
		self.Layout()

	def _etkinlik(self):
		self.okuD.SetLabel("Duraklat" if self.durum == OKUYOR else "Oku")
		self.okuD.Enable(bool(self.dinleme and len(self.dinleme)))

	def _okumaAyari(self):
		o = self.dosyaOkurAyari()
		if o is None:
			raise RuntimeError("Kurulu NetOkur sesi yok.")
		o.hiz = self.hiz.GetValue()
		return o

	def _baslat(self, kip, onEk=()):
		try:
			ayar = self._okumaAyari()
		except Exception as h:
			_hata(self, str(h))
			self.durum = BOS
			self._etkinlik()
			return False
		self.okuyucu.baslat(self.sira, kip, onEk, ayar)
		return True

	# --- what the reading thread reports ---

	def _cumleBasladi(self, i):
		if not self or self.dinleme is None:
			return
		self.sira = i
		self._goster()
		self.dinleme.kalinanYeriKaydet(i)

	def _sustu(self, neden):
		if not self:
			return
		if neden == "son" and self.dinleme:
			self.dinleme.kalinanYeriSil()
		if neden == "hata":
			_hata(self, "Okunamadı. Ayrıntı NVDA günlüğünde.")
		self.durum = BOS
		self._etkinlik()

	# --- the commands ---

	@property
	def _hazir(self):
		return self.dinleme is not None and len(self.dinleme) > 0

	def okuDuraklat(self):
		if not self._hazir:
			return
		if self.durum == OKUYOR:
			self.okuyucu.duraklat(True)
			self.durum = DURAKLATILDI
			self.dinleme.kalinanYeriKaydet(self.sira)
		elif self.durum == DURAKLATILDI:
			self.okuyucu.duraklat(False)
			self.durum = OKUYOR
		elif self._baslat("surekli"):
			self.durum = OKUYOR
		self._etkinlik()

	def git(self, nasil, yon):
		"""Moves to a sentence: reading goes on from there, or (when not reading) only it is said."""
		if not self._hazir:
			return
		d = self.dinleme
		if nasil == "cumle":
			yeni = self.sira + yon
		elif nasil == "paragraf":
			yeni = d.paragrafBasi(self.sira, yon)
		elif nasil == "sayfa":
			yeni = d.sayfaBasi(self.sira, yon)
		elif nasil == "bas":
			yeni = 0
		elif nasil == "son":
			yeni = len(d) - 1
		else:
			yeni = yon
		yeni = max(0, min(len(d) - 1, yeni))
		okuyordu = self.durum == OKUYOR
		self.sira = yeni
		self._goster()
		d.kalinanYeriKaydet(yeni)
		if self._baslat("surekli" if okuyordu else "tek"):
			self.durum = OKUYOR if okuyordu else TEK
		self._etkinlik()

	def _bildir(self, metin):
		"""Says a short message with the reading voice; while reading, the sentence is read
		again after it."""
		okuyordu = self.durum == OKUYOR
		if self._baslat("surekli" if okuyordu else "yalniz", [metin]):
			self.durum = OKUYOR if okuyordu else TEK
		self._etkinlik()

	def konumuSoyle(self):
		if not self._hazir:
			return
		k = self.dinleme.konumMetni(self.sira)
		self._bildir(k[:1].upper() + k[1:] + self._uykuMetni() + ".")

	def hizDegistir(self, adim):
		eski = self.hiz.GetValue()
		yeni = max(-10, min(10, eski + adim))
		self.hiz.SetValue(yeni)
		self._hizKaydet()
		if self._hazir:
			self._bildir("Hız en %s, %d" % ("yüksek" if adim > 0 else "düşük", yeni) if yeni == eski else "Hız %d" % yeni)
		else:
			ui.message("Hız %d" % yeni)

	def _hizKaydet(self):
		a = ayarlar.Ayarlar()
		a.dosyaOkurKoy("dinleHiz", self.hiz.GetValue())
		try:
			a.kaydet()
		except OSError:
			log.error("NetOkur: dinleme hızı kaydedilemedi", exc_info=True)

	def yerImiEkleKaldir(self):
		if not self._hazir:
			return
		d = self.dinleme
		eklendi = d.yerImiEkleKaldir(self.sira, self.sira)
		self._bildir("Yer imi eklendi, %d yer imi." % len(d.yerImleri) if eklendi else "Yer imi kaldırıldı.")

	def yerImineGit(self, yon):
		"""B and Shift+B: the next or the previous bookmark from here."""
		if not self._hazir:
			return
		d = self.dinleme
		if not d.yerImleri:
			self._bildir("Bu belgede yer imi yok. Ctrl+B ile ekleyebilirsiniz.")
			return
		hedef = d.yerImi(self.sira, yon)
		if hedef is None:
			self._bildir("Sonra yer imi yok." if yon > 0 else "Önce yer imi yok.")
			return
		self.git("yer", hedef)

	def yerImleriPenceresi(self):
		if not self._hazir:
			return
		if self.durum == OKUYOR:
			self.okuDuraklat()
		d = self.dinleme
		with YerImiPenceresi(self, [(i, d.yerImiMetni(i)) for i in d.yerImleri]) as p:
			sonuc = p.ShowModal()
			d.yerImleriniAyarla(p.kalanlar, self.sira)
			secilen = p.secilen
		self.alan.SetFocus()
		if sonuc == wx.ID_OK and secilen is not None:
			self.git("yer", secilen)

	def durdur(self):
		"""Stops listening; the place is kept."""
		if self.durum != BOS:
			self.okuyucu.dur()
			if self.dinleme:
				self.dinleme.kalinanYeriKaydet(self.sira)
		self.durum = BOS
		self._etkinlik()

	# --- sleep timer ---

	def _uykuKur(self):
		i = self.uykuSure.GetSelection()
		self.uykuSonu = None
		self.uykuSayfa = -1
		self._uyariVerildi = False
		if i <= 0:
			self.uykuSaati.Stop()
			return
		if i < len(UYKU_DAKIKALARI):
			self.uykuSonu = datetime.datetime.now() + datetime.timedelta(minutes=UYKU_DAKIKALARI[i])
		else:
			self.uykuSayfa = self.dinleme.sayfalar[self.sira] if self._hazir else 0
		self.uykuSaati.Start(1000)

	def uykuDoldu(self, sonraki):
		"""Whether the reading must stop before sentence sonraki (asked by the reading thread)."""
		if self.uykuSonu is not None and datetime.datetime.now() >= self.uykuSonu:
			return True
		d = self.dinleme
		return self.uykuSayfa >= 0 and d is not None and sonraki < len(d) and d.sayfalar[sonraki] != self.uykuSayfa

	def uyariZamani(self):
		"""Once, a minute before the sleep timer runs out (asked by the reading thread)."""
		if self.uykuSonu is None or self._uyariVerildi:
			return False
		if datetime.datetime.now() >= self.uykuSonu - datetime.timedelta(minutes=1):
			self._uyariVerildi = True
			return True
		return False

	def _uykuDenetle(self):
		# While paused or not reading, the time is not waited for a sentence end; a sentence
		# that runs half a minute past it is not waited for either.
		if self.uykuSonu is None or datetime.datetime.now() < self.uykuSonu:
			return
		if self.durum != OKUYOR or datetime.datetime.now() >= self.uykuSonu + datetime.timedelta(seconds=30):
			self._uykuBitir()

	def _uykuBitir(self):
		if not self:
			return
		islem = UYKU_ISLEMLERI[max(0, self.uykuIslem.GetSelection())][0]
		self.uykuSaati.Stop()
		self.uykuSonu = None
		self.uykuSayfa = -1
		self.uykuSure.SetSelection(0)
		self.durdur()
		metin = "Uyku zamanlayıcısı doldu, okuma durdu." + {
			"uyku": " Bilgisayar bir dakika sonra uyku moduna alınacak.",
			"kapat": " Bilgisayar bir dakika sonra kapatılacak.",
		}.get(islem, "")
		# Said with the reading voice: the screen reader may have been silenced for listening.
		self._bildir(metin)
		if islem == "yok":
			return
		with GeriSayim(self, islem, "Uyku zamanlayıcısı doldu.") as g:
			if g.ShowModal() != wx.ID_OK:
				return
		try:
			gucIslemi(islem)
		except Exception as h:
			log.error("NetOkur: güç işlemi yapılamadı", exc_info=True)
			_hata(self, "Bilgisayar %s: %s" % ("uyku moduna alınamadı" if islem == "uyku" else "kapatılamadı", h))

	def _uykuMetni(self):
		if self.uykuSonu is not None:
			dk = max(1, -(-int((self.uykuSonu - datetime.datetime.now()).total_seconds()) // 60))
			return ", uyku zamanlayıcısına %d dakika kaldı" % dk
		return ", okuma bu sayfanın sonunda duracak" if self.uykuSayfa >= 0 else ""

	def kapat(self):
		"""Closing the window stops listening; the place is kept for next time."""
		self.durdur()
		self.okuyucu.kapat()
		self.uykuSaati.Stop()
		if DinleAlani.pencere is self:
			DinleAlani.pencere = None
		from . import GlobalPlugin

		GlobalPlugin.dinle = None
		self.Destroy()
