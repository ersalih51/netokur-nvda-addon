# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: where everything lives, and the add-on's own settings.
#
# Nothing is in the registry or in nvda.ini (NVDA itself keeps the voice, rate, pitch and
# volume there, as for every synthesizer). In the add-on's own folder:
#   veri\       the user's data: Ayarlar.ini, Sozluk.txt, kurallar\ (changed rule lists),
#               GvzSozluk.txt (changes to the GVZ voices' own dictionary)
# The engine and the voices are not in the add-on: the voice manager downloads them into
# NetOkur in NVDA's settings folder, where an update of the add-on (NVDA writes the add-on's
# folder anew) leaves them:
#   NetOkur\motor\<version>\   the engine package:
#       motor\      the NetOkur engine and the libraries it needs
#       gvz\        GvzMotor.dll, the engine of the GVZ and GVZ Plus voices
#       katman\     netokur.dll, the NetOkur layer
#       kurallar\   the engine's Turkish rule lists as they come
#   NetOkur\sesler\<add-on id>\<version>\   a voice: bilgi.ini and its voice file. A GVZ
#       voice says "motor = gvz" there and brings its abbreviation list (abbr.txt).
# A new version goes into a folder of its own, as the files of the one in use are open while
# NVDA runs; the older ones are removed at NVDA's next start (temizle). A removed voice that
# is still open gets a .sil file and goes the same way.
# Voices installed as add-ons (NetOkur 2026.12) are still found, with ses\bilgi.ini.

import configparser
import datetime
import io
import os
import re
import shutil
import zipfile

import addonHandler
import globalVars
from logHandler import log

KLASOR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VERI = os.path.join(KLASOR, "veri")
DIS = os.path.join(globalVars.appArgs.configPath, "NetOkur")
MOTOR_KOKU = os.path.join(DIS, "motor")
SES_KOKU = os.path.join(DIS, "sesler")
MOTOR_KIMLIGI = "netokurMotor"
SIL = ".sil"
# Set by motoruBul: the engine package in use.
MOTOR_SURUMU = MOTOR_KLASORU = MOTOR = GVZ_MOTOR = KATMAN = OZGUN_KURALLAR = None
AYAR_DOSYASI = os.path.join(VERI, "Ayarlar.ini")
SOZLUK = os.path.join(VERI, "Sozluk.txt")
GVZ_SOZLUK = os.path.join(VERI, "GvzSozluk.txt")
KURALLAR = os.path.join(VERI, "kurallar")

# The four rule files the engine reads next to the voice file (measured: nothing else is needed).
KURAL_DOSYALARI = ("1055.xml", "abbr1055.txt", "transformation1055.txt", "phonemes1055.txt")

# name in Ayarlar.ini: (default, lowest, highest)
GENEL = {
	"sozluk": (1, 0, 1),
	"ekHiz": (100, 100, 400),
	"kirp": (1, 0, 1),
	"sonSessizlikMs": (50, 0, 2000),
	"enUzunDuraklama": (0, 0, 5000),
	"sinirlayici": (1, 0, 1),
	"tiz": (0, -12, 12),
	"bas": (0, -12, 12),
	"yanki": (0, 0, 100),
	"sesEsitle": (0, 0, 1),
	# NVDA's wait before a character's description ("a ... Adana"), in milliseconds;
	# 0: the description alone ("Adana").
	"karakterGecikmesi": (1000, 0, 3000),
}
# Per voice, in its own section [ses <code>]. Its own treble, bass and reverb count only
# with ozel = 1; esitleme is the measured loudness correction, used with sesEsitle = 1.
SES_BASINA = {
	"seviye": (20, 1, 100),
	"ozel": (0, 0, 1),
	"tiz": (0, -12, 12),
	"bas": (0, -12, 12),
	"yanki": (0, 0, 100),
	"esitleme": (100, 25, 400),
	# GVZ voices only, as in the program: NetOkur's engine rule lists too (off), and, for the
	# ones made of recorded speech, the later GVZ update's speed handling (on).
	"netOkurSozlugu": (0, 0, 1),
	"gelismisHiz": (1, 0, 1),
}
# The settings of the Konuşma tab, which "Varsayılanlara dön" puts back.
KONUSMA = ("kirp", "sonSessizlikMs", "enUzunDuraklama", "ekHiz", "tiz", "bas", "yanki", "sinirlayici", "karakterGecikmesi")

# Presets of treble, bass and reverb: (name, treble, bass, reverb). The user's own are
# kept in sections [hazir <name>].
YERLESIK_HAZIRLAR = (
	("Sesin kendisi", 0, 0, 0),
	("Net ve açık", 5, 0, 0),
	("Dolgun", 2, 4, 0),
	("Yumuşak ve sakin", -4, 2, 15),
	("Küçük oda", 0, 0, 30),
	("Geniş salon", 2, 1, 60),
	("Gece", -6, -3, 0),
)

# The order of the fields of NkAyar in netokur.dll.
NKAYAR_ALANLARI = ("sozluk", "ekHiz", "kirp", "sonSessizlikMs", "enUzunDuraklama", "sinirlayici", "seviye", "tiz", "bas", "yanki", "esitleme")


def _sinirla(deger, en, cok):
	return max(en, min(cok, deger))


class Ayarlar:
	"""The settings in veri\\Ayarlar.ini; missing or broken values fall back to the defaults."""

	def __init__(self):
		self._ini = configparser.ConfigParser(interpolation=None)
		self._ini.optionxform = str
		try:
			self._ini.read(AYAR_DOSYASI, encoding="utf-8")
		except (configparser.Error, OSError):
			log.warning("NetOkur: Ayarlar.ini okunamadı, varsayılanlar kullanılıyor", exc_info=True)
			self._ini = configparser.ConfigParser(interpolation=None)
			self._ini.optionxform = str

	def _al(self, bolum, ad, tanim):
		varsayilan, en, cok = tanim
		try:
			return _sinirla(self._ini.getint(bolum, ad, fallback=varsayilan), en, cok)
		except ValueError:
			return varsayilan

	def genel(self, ad):
		return self._al("genel", ad, GENEL[ad])

	def ses(self, kod, ad):
		"""A voice's own value; its treble, bass and reverb start from the general ones."""
		tanim = SES_BASINA[ad]
		if ad in GENEL:
			tanim = (self.genel(ad),) + tanim[1:]
		return self._al("ses " + kod, ad, tanim)

	def koy(self, ad, deger, kod=None):
		bolum = "genel" if kod is None else "ses " + kod
		if not self._ini.has_section(bolum):
			self._ini.add_section(bolum)
		self._ini.set(bolum, ad, str(int(deger)))

	def varsayilanlaraDon(self, adlar):
		if self._ini.has_section("genel"):
			for ad in adlar:
				self._ini.remove_option("genel", ad)

	def hazirlar(self):
		"""The presets: the built-in ones, then the user's own in the order of their names.
		Each is (name, treble, bass, reverb, built in)."""
		kendi = []
		for bolum in self._ini.sections():
			if bolum.startswith("hazir "):
				t = [self._al(bolum, ad, GENEL[ad]) for ad in ("tiz", "bas", "yanki")]
				kendi.append((bolum[6:], *t, False))
		kendi.sort(key=lambda h: h[0].lower())
		return [(*h, True) for h in YERLESIK_HAZIRLAR] + kendi

	def hazirKoy(self, ad, tiz, bas, yanki):
		bolum = "hazir " + ad
		if not self._ini.has_section(bolum):
			self._ini.add_section(bolum)
		for anahtar, deger in (("tiz", tiz), ("bas", bas), ("yanki", yanki)):
			self._ini.set(bolum, anahtar, str(int(deger)))

	def hazirSil(self, ad):
		self._ini.remove_section("hazir " + ad)

	# Dosya Okur's own settings, in the section [dosyaokur].

	def dosyaOkur(self, ad, varsayilan):
		"""A value of the same type as the default (int, bool or str)."""
		deger = self._ini.get("dosyaokur", ad, fallback=None)
		if deger is None:
			return varsayilan
		if isinstance(varsayilan, bool):
			return deger.strip() not in ("0", "", "False")
		if isinstance(varsayilan, int):
			try:
				return int(deger)
			except ValueError:
				return varsayilan
		return deger

	def dosyaOkurKoy(self, ad, deger):
		if not self._ini.has_section("dosyaokur"):
			self._ini.add_section("dosyaokur")
		self._ini.set("dosyaokur", ad, str(int(deger)) if isinstance(deger, bool) else str(deger))

	def metin(self):
		yazi = io.StringIO()
		self._ini.write(yazi)
		return yazi.getvalue()

	def kaydet(self):
		os.makedirs(VERI, exist_ok=True)
		gecici = AYAR_DOSYASI + ".yeni"
		with open(gecici, "w", encoding="utf-8") as f:
			self._ini.write(f)
		os.replace(gecici, AYAR_DOSYASI)

	def katmanIcin(self, kod):
		"""The values for NkAyar, in its field order."""
		d = {ad: self.genel(ad) for ad in NKAYAR_ALANLARI if ad in GENEL}
		d["seviye"] = self.ses(kod, "seviye")
		if self.ses(kod, "ozel"):
			for ad in ("tiz", "bas", "yanki"):
				d[ad] = self.ses(kod, ad)
		d["esitleme"] = self.ses(kod, "esitleme") if self.genel("sesEsitle") else 0
		return [d[ad] for ad in NKAYAR_ALANLARI]


class SesBilgisi:
	def __init__(self, kod, ad, dosya, klasor, gvz=None):
		self.kod = kod        # e.g. Gul16k
		self.ad = ad          # e.g. Gül
		self.dosya = dosya    # the voice file's full path
		self.klasor = klasor  # the voice's folder, with bilgi.ini
		# A GVZ voice: its bilgi.ini [ses] values abbr (full path), kazanc, deneme, hiz; else None.
		self.gvz = gvz


def surumParcalari(surum):
	"""2026.12 -> (2026, 12); a version that is not numbers sorts first."""
	try:
		return tuple(int(p) for p in surum.split("."))
	except ValueError:
		return ()


def _surumler(klasor):
	"""The finished version folders in a folder, the newest first: [(version, path)]."""
	try:
		adlar = os.listdir(klasor)
	except OSError:
		return []
	bulunan = [(ad, os.path.join(klasor, ad)) for ad in adlar if surumParcalari(ad)]
	bulunan = [(s, y) for s, y in bulunan if os.path.isdir(y)]
	return sorted(bulunan, key=lambda x: surumParcalari(x[0]), reverse=True)


def motoruBul():
	"""Takes the newest engine package; called at the start and after one is installed."""
	global MOTOR_SURUMU, MOTOR_KLASORU, MOTOR, GVZ_MOTOR, KATMAN, OZGUN_KURALLAR
	bulunan = _surumler(MOTOR_KOKU)
	MOTOR_SURUMU, MOTOR_KLASORU = bulunan[0] if bulunan else (None, os.path.join(MOTOR_KOKU, "yok"))
	MOTOR = os.path.join(MOTOR_KLASORU, "motor", "gvzsapitts.dll")
	GVZ_MOTOR = os.path.join(MOTOR_KLASORU, "gvz", "GvzMotor.dll")
	KATMAN = os.path.join(MOTOR_KLASORU, "katman", "netokur.dll")
	OZGUN_KURALLAR = os.path.join(MOTOR_KLASORU, "kurallar")


motoruBul()


def motorVar():
	return os.path.isfile(KATMAN) and os.path.isfile(MOTOR)


def kuruluSesPaketleri():
	"""The voices installed by the voice manager: {add-on id: (version, folder)}."""
	sonuc = {}
	try:
		adlar = os.listdir(SES_KOKU)
	except OSError:
		return sonuc
	for ad in adlar:
		klasor = os.path.join(SES_KOKU, ad)
		if os.path.exists(os.path.join(klasor, SIL)):
			continue
		bulunan = _surumler(klasor)
		if bulunan and os.path.isfile(os.path.join(bulunan[0][1], "bilgi.ini")):
			sonuc[ad] = bulunan[0]
	return sonuc


def _sesOku(bilgi):
	"""A voice from its bilgi.ini (the files are next to it), or None."""
	klasor = os.path.dirname(bilgi)
	ini = configparser.ConfigParser(interpolation=None)
	try:
		ini.read(bilgi, encoding="utf-8")
		kod = ini.get("ses", "kod")
		ad = ini.get("ses", "ad")
		dosya = os.path.join(klasor, ini.get("ses", "dosya"))
		motor = ini.get("ses", "motor", fallback="netokur")
		gvz = None
		if motor == "gvz":
			gvz = {
				"abbr": os.path.join(klasor, ini.get("ses", "abbr", fallback="abbr.txt")),
				"kazanc": ini.get("ses", "kazanc", fallback=""),
				"deneme": ini.get("ses", "deneme", fallback=""),
				"hiz": ini.get("ses", "hiz", fallback="0") == "1",
			}
		elif motor != "netokur":
			return None  # a voice for an engine this driver does not have
	except (configparser.Error, OSError):
		log.warning("NetOkur: %s okunamadı", bilgi, exc_info=True)
		return None
	# NetOkur's own voices are named "Gül" in their packages; beside "GVZ Gül" they are
	# shown as "NetOkur Gül", as in the program.
	if gvz is None and not ad.startswith("NetOkur"):
		ad = "NetOkur " + ad
	if not os.path.isfile(dosya) or (gvz is not None and not os.path.isfile(GVZ_MOTOR)):
		return None
	return SesBilgisi(kod, ad, dosya, klasor, gvz)


def sesEklentileri():
	"""Voices installed as add-ons (NetOkur 2026.12) that are running: [(add-on, its ses folder)]."""
	sonuc = []
	for eklenti in addonHandler.getRunningAddons():
		klasor = os.path.join(eklenti.path, "ses")
		if os.path.isfile(os.path.join(klasor, "bilgi.ini")):
			sonuc.append((eklenti, klasor))
	return sonuc


def sesleriBul():
	"""The voices that can speak, by code, in the order of their names; none without the engine.
	A voice in both places (just moved out of its add-on) is taken from the voice manager's."""
	if not motorVar():
		return {}
	sesler = {}
	klasorler = [k for e, k in sesEklentileri()] + [y for s, y in kuruluSesPaketleri().values()]
	for klasor in klasorler:
		ses = _sesOku(os.path.join(klasor, "bilgi.ini"))
		if ses is not None:
			sesler[ses.kod] = ses
	return dict(sorted(sesler.items(), key=lambda s: s[1].ad))


def temizle():
	"""At NVDA's start: the older versions of the engine and the voices, and the removed
	voices, are deleted, while none of them is open yet."""
	for s, yol in _surumler(MOTOR_KOKU)[1:]:
		shutil.rmtree(yol, ignore_errors=True)
	try:
		adlar = os.listdir(SES_KOKU)
	except OSError:
		adlar = []
	for ad in adlar:
		klasor = os.path.join(SES_KOKU, ad)
		if os.path.exists(os.path.join(klasor, SIL)):
			shutil.rmtree(klasor, ignore_errors=True)
			continue
		for s, yol in _surumler(klasor)[1:]:
			shutil.rmtree(yol, ignore_errors=True)
	# Unfinished extractions (NVDA closed during one): <version>.yeni.
	for kok in [MOTOR_KOKU] + [os.path.join(SES_KOKU, a) for a in adlar]:
		try:
			for ad in os.listdir(kok):
				if ad.endswith(".yeni"):
					shutil.rmtree(os.path.join(kok, ad), ignore_errors=True)
		except OSError:
			pass


def gvzDegerleri(ses, a):
	"""A GVZ voice's values for GvzMotor.dll, as netokur.dll takes them: "name=value" lines.
	Given these, the engine looks at nothing in the registry."""
	d = [("GvzAbbr", ses.gvz["abbr"]), ("GvzSozluk", GVZ_SOZLUK)]
	for ad, deger in (("GvzKazanc", ses.gvz["kazanc"]), ("GvzDeneme", ses.gvz["deneme"])):
		if deger:
			d.append((ad, deger))
	d.append(("GvzGelismisHiz", str(a.ses(ses.kod, "gelismisHiz") if ses.gvz["hiz"] else 1)))
	ns = a.ses(ses.kod, "netOkurSozlugu")
	d.append(("GvzNetOkurSozlugu", str(ns)))
	if ns:
		d.append(("GvzNetOkurKurallari", kuralKlasoru()))
	return "\n".join("%s=%s" % x for x in d)


def kuralKlasoru():
	"""The rule lists in use: the user's changed ones once there are any, else the original ones."""
	if all(os.path.isfile(os.path.join(KURALLAR, d)) for d in KURAL_DOSYALARI):
		return KURALLAR
	return OZGUN_KURALLAR


def kurallariYerlestir(ses):
	"""The engine reads its rule lists next to the voice file: the ones in use are put there,
	where a different copy is found. The voice add-on's folder goes with it on removal."""
	kaynak = kuralKlasoru()
	for d in KURAL_DOSYALARI:
		k = os.path.join(kaynak, d)
		h = os.path.join(ses.klasor, d)
		try:
			if os.path.isfile(h) and os.path.getsize(h) == os.path.getsize(k):
				with open(k, "rb") as a, open(h, "rb") as b:
					if a.read() == b.read():
						continue
			shutil.copyfile(k, h)
		except OSError:
			log.error("NetOkur: %s, %s klasörüne konamadı", d, ses.klasor, exc_info=True)


# --- Full backup: one zip file with everything in veri ---

YEDEK_BASLIGI = "# NetOkur NVDA tam yedek 1"


class YedekHatasi(Exception):
	pass


_DINLE_DOSYASI = re.compile(r"^dinle/[0-9A-F]{16}\.json$")


def _dinleDosyalari():
	"""Dinle's files now in veri\\dinle (where the listening stopped, bookmarks), by name."""
	klasor = os.path.join(VERI, "dinle")
	if not os.path.isdir(klasor):
		return []
	return [a for a in ("dinle/" + d for d in sorted(os.listdir(klasor))) if _DINLE_DOSYASI.match(a)]


def _yedektekiler():
	"""The files a backup holds, by their name in it: the settings, the dictionary, the
	changed rule lists, the GVZ dictionary changes and Dinle's places and bookmarks.
	Nothing else is read from a backup."""
	return ["Sozluk.txt", "GvzSozluk.txt"] + ["kurallar/" + d for d in KURAL_DOSYALARI] + _dinleDosyalari()


def yedekAl(yol, ayarMetni, surum):
	"""Writes the backup; the settings are given as text, as they are in the window now."""
	gecici = yol + ".yeni"
	with zipfile.ZipFile(gecici, "w", zipfile.ZIP_DEFLATED) as z:
		z.writestr(
			"NetOkurYedek.txt",
			"%s\r\nTarih\t%s\r\nSurum\t%s\r\n" % (YEDEK_BASLIGI, datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), surum),
		)
		z.writestr("Ayarlar.ini", ayarMetni)
		for ad in _yedektekiler():
			kaynak = os.path.join(VERI, *ad.split("/"))
			if os.path.isfile(kaynak):
				z.write(kaynak, ad)
	os.replace(gecici, yol)


def yedegiOku(yol):
	"""The files of a backup by name, after checking that it is one."""
	try:
		with zipfile.ZipFile(yol) as z:
			adlar = set(z.namelist())
			if "NetOkurYedek.txt" not in adlar or not z.read("NetOkurYedek.txt").decode("utf-8-sig").startswith(YEDEK_BASLIGI):
				raise YedekHatasi("Bu dosya bir NetOkur yedeği değil.")
			return {ad: z.read(ad) for ad in adlar if ad in ["Ayarlar.ini"] + _yedektekiler() or _DINLE_DOSYASI.match(ad)}
	except (zipfile.BadZipFile, OSError, UnicodeDecodeError):
		raise YedekHatasi("Yedek dosyası okunamadı.")


def yedegiYukle(dosyalar):
	"""Puts the files of a backup in place of the ones in veri; what the backup does not
	have is removed, so everything is as it was when the backup was taken. Returns True
	when the engine's rule lists changed (they are heard after NVDA starts again)."""
	os.makedirs(KURALLAR, exist_ok=True)
	dinleKlasoru = os.path.join(VERI, "dinle")
	os.makedirs(dinleKlasoru, exist_ok=True)
	kurallarDegisti = False
	adlar = ["Ayarlar.ini"] + _yedektekiler()
	adlar += [a for a in sorted(dosyalar) if a not in adlar]
	for ad in adlar:
		hedef = os.path.join(VERI, *ad.split("/"))
		eski = None
		if os.path.isfile(hedef):
			with open(hedef, "rb") as f:
				eski = f.read()
		if ad in dosyalar:
			gecici = hedef + ".yeni"
			with open(gecici, "wb") as f:
				f.write(dosyalar[ad])
			os.replace(gecici, hedef)
		elif eski is not None:
			os.remove(hedef)
		if ad.startswith("kurallar/") and eski != dosyalar.get(ad):
			kurallarDegisti = True
	for klasor in (KURALLAR, dinleKlasoru):
		if not os.listdir(klasor):
			os.rmdir(klasor)
	return kurallarDegisti


# --- The own pronunciation dictionary: veri\Sozluk.txt, read by netokur.dll ---
# UTF-8, "written<TAB>spoken<TAB>flags" per line, flags B (match case) and K (whole word);
# the NetOkur program's files and exports are the same, so they can be imported here.

SOZLUK_BASLIGI = "# NetOkur Sözlük 1"


class SozlukKaydi:
	def __init__(self, yazilis="", okunus="", harfDuyarli=False, tamKelime=True):
		self.yazilis = yazilis
		self.okunus = okunus
		self.harfDuyarli = harfDuyarli
		self.tamKelime = tamKelime

	def secenekler(self):
		parcalar = []
		if self.tamKelime:
			parcalar.append("tam kelime")
		if self.harfDuyarli:
			parcalar.append("büyük-küçük harf duyarlı")
		return ", ".join(parcalar) if parcalar else "her yerde"

	def __str__(self):
		return "%s, okunuşu %s, %s" % (self.yazilis, self.okunus or "boş", self.secenekler())


def sozlukOku(yol=SOZLUK):
	kayitlar = []
	if not os.path.isfile(yol):
		return kayitlar
	with open(yol, encoding="utf-8-sig") as f:
		for satir in f.read().splitlines():
			if not satir or satir.startswith("#"):
				continue
			p = satir.split("\t")
			if len(p) < 2 or not p[0]:
				continue
			bayrak = p[2] if len(p) > 2 else ""
			kayitlar.append(SozlukKaydi(p[0], p[1], "B" in bayrak, "K" in bayrak))
	return kayitlar


def _temizle(s):
	return (s or "").replace("\t", " ").replace("\r", " ").replace("\n", " ")


def sozlukYaz(kayitlar, yol=SOZLUK):
	"""Written to a temporary file first, so netokur.dll never reads half a file."""
	satirlar = [SOZLUK_BASLIGI]
	for k in kayitlar:
		satirlar.append(
			"%s\t%s\t%s%s" % (_temizle(k.yazilis), _temizle(k.okunus), "B" if k.harfDuyarli else "", "K" if k.tamKelime else "")
		)
	klasor = os.path.dirname(yol)
	if klasor:
		os.makedirs(klasor, exist_ok=True)
	gecici = yol + ".yeni"
	with open(gecici, "w", encoding="utf-8-sig", newline="\r\n") as f:
		f.write("\n".join(satirlar) + "\n")
	os.replace(gecici, yol)
