# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the voice manager and the update check of the engine and the voices.
#
# The list of the packages and their latest versions is paketler.txt in the add-on's GitHub
# repository, one line each:
#   id TAB version TAB page TAB download address TAB size in bytes TAB SHA-256 TAB name
# The engine package (netokurMotor) is a zip; a voice is the ses folder of its .nvda-addon
# file of NetOkur 2026.12, which is read only as an archive: it is not installed as an
# add-on and nothing in it is run. The voice manager lists the voices with their size and
# state; the chosen ones are downloaded one at a time, checked against their SHA-256 and
# unpacked into NetOkur in NVDA's settings folder (ayarlar), or removed. The engine package
# comes first, by itself, when it is missing or older. NVDA need not restart: the
# synthesizer is loaded again with the new voices. The add-on itself is updated by NVDA's
# add-on store, not here.
# Voices installed as add-ons (NetOkur 2026.12) are moved into the same folder once, at
# NVDA's start (tasimayiSor), from the computer itself.
# Downloads go to %TEMP%\NetOkur-NVDA, each file is deleted after it is unpacked, and the
# folder is removed at the end, at NVDA's next start and when the add-on is removed.

import configparser
import datetime
import hashlib
import os
import shutil
import tempfile
import threading
import time
import urllib.request
import zipfile

import addonHandler
import core
import gui
import synthDriverHandler
import ui
import wx
from gui import guiHelper, nvdaControls
from logHandler import log

from synthDrivers.netokur import ayarlar, katman

from .ortak import _bilgi, _hata, _sor

DEPO = "https://github.com/ersalih51/netokur-nvda-addon"
LISTE = "https://raw.githubusercontent.com/ersalih51/netokur-nvda-addon/main/paketler.txt"
# Packages are taken only from the repository's own release pages.
INDIRME_KOKU = DEPO + "/releases/download/"
MOTOR = ayarlar.MOTOR_KIMLIGI
GECICI = os.path.join(tempfile.gettempdir(), "NetOkur-NVDA")
# Kept with the user's data, so an update of the add-on keeps it (installTasks copies veri).
DURUM = os.path.join(ayarlar.VERI, "Guncelleme.ini")
# Called after voices were installed, moved or removed (the NetOkur menu is made again).
degisince = []


class Satir:
	"""One line of paketler.txt; for a voice moved out of its add-on, yerel is its ses folder."""

	def __init__(self, parcalar):
		self.kod = parcalar[0]
		self.surum = parcalar[1]
		self.sayfa = parcalar[2] if len(parcalar) > 2 and parcalar[2] else DEPO + "/releases"
		self.adres = self.sha = self.ad = None
		self.boyut = 0
		self.yerel = self.eklenti = None
		if len(parcalar) >= 7:
			try:
				self.boyut = int(parcalar[4])
			except ValueError:
				self.boyut = 0
			self.adres, self.sha, self.ad = parcalar[3], parcalar[5].lower(), parcalar[6]

	@property
	def indirilebilir(self):
		return bool(self.adres and self.adres.startswith(INDIRME_KOKU) and self.sha and self.boyut > 0 and self.ad)


def listeyiAl():
	istek = urllib.request.Request("%s?t=%d" % (LISTE, int(time.time())), headers={"User-Agent": "NetOkur"})
	with urllib.request.urlopen(istek, timeout=15) as yanit:
		metin = yanit.read().decode("utf-8")
	satirlar = []
	for s in metin.replace("\r", "").split("\n"):
		if not s.strip() or s.lstrip().startswith("#"):
			continue
		p = [x.strip() for x in s.split("\t")]
		if len(p) >= 2 and p[0]:
			satirlar.append(Satir(p))
	return satirlar


def _parcalar(surum):
	sonuc = []
	for p in (surum or "0").split("."):
		try:
			sonuc.append(int(p))
		except ValueError:
			sonuc.append(0)
	return sonuc


def karsilastir(a, b):
	"""2026.11 < 2026.11.1 < 2026.12 < 2027.1; a missing part counts as 0."""
	x, y = _parcalar(a), _parcalar(b)
	n = max(len(x), len(y))
	x += [0] * (n - len(x))
	y += [0] * (n - len(y))
	return (x > y) - (x < y)


def kurulu():
	"""The installed packages by id, the engine package with them: {id: version}."""
	k = {kod: s for kod, (s, y) in ayarlar.kuruluSesPaketleri().items()}
	if ayarlar.motorVar():
		k[MOTOR] = ayarlar.MOTOR_SURUMU
	return k


def boyutYaz(bayt):
	if bayt >= 1000 * 1024 * 1024:
		return ("%.1f GB" % (bayt / (1024.0**3))).replace(".", ",")
	return "%d MB" % max(1, round(bayt / (1024.0 * 1024)))


def _durumOku():
	ini = configparser.ConfigParser(interpolation=None)
	try:
		ini.read(DURUM, encoding="utf-8")
	except (configparser.Error, OSError):
		pass
	if not ini.has_section("guncelleme"):
		ini.add_section("guncelleme")
	return ini


def _durumYaz(ad, deger):
	ini = _durumOku()
	ini.set("guncelleme", ad, deger)
	try:
		os.makedirs(ayarlar.VERI, exist_ok=True)
		with open(DURUM, "w", encoding="utf-8") as f:
			ini.write(f)
	except OSError:
		log.error("NetOkur: güncelleme durumu yazılamadı", exc_info=True)


def acilistaDenetle():
	return _durumOku().get("guncelleme", "acilista", fallback="1") != "0"


def geciciyiTemizle():
	shutil.rmtree(GECICI, ignore_errors=True)


def _motorSatiri(satirlar):
	"""The engine package's line when it has to come (missing or older), else None."""
	m = next((s for s in satirlar if s.kod == MOTOR and s.indirilebilir), None)
	if m is None:
		return None
	if not ayarlar.motorVar() or karsilastir(m.surum, ayarlar.MOTOR_SURUMU) > 0:
		return m
	return None


def _yeniler(satirlar):
	"""The installed packages with a newer version in the list, the engine package first."""
	k = kurulu()
	sonuc = [s for s in satirlar if s.indirilebilir and s.kod in k and karsilastir(s.surum, k[s.kod]) > 0]
	if ayarlar.kuruluSesPaketleri() and not ayarlar.motorVar():
		# Voices without the engine (it was deleted): it comes too.
		m = _motorSatiri(satirlar)
		if m is not None:
			sonuc.append(m)
	sonuc.sort(key=lambda s: s.kod != MOTOR)
	return sonuc


def _ad(s):
	return "NetOkur motoru" if s.kod == MOTOR else (s.ad or s.kod)


def denetle():
	"""The update check of the engine and the voices at NVDA's start, at most once a day; only a
	new version is reported. Nothing about the user is sent."""
	bugun = datetime.date.today().isoformat()
	if not acilistaDenetle() or _durumOku().get("guncelleme", "son", fallback="") == bugun:
		return
	_durumYaz("son", bugun)

	def calis():
		try:
			satirlar = listeyiAl()
		except Exception:
			log.debugWarning("NetOkur: güncelleme listesi alınamadı", exc_info=True)
			return
		wx.CallAfter(_sonuc, satirlar)

	threading.Thread(target=calis, name="NetOkur güncelleme", daemon=True).start()


def _sonuc(satirlar):
	yeniler = _yeniler(satirlar)
	if not yeniler:
		return
	k = kurulu()
	satir = "\n".join(
		"%s: %s (%s%s)" % (
			_ad(s), s.surum, ("sizdeki %s, " % k[s.kod]) if s.kod in k else "", boyutYaz(s.boyut)
		)
		for s in yeniler
	)
	if _sor(gui.mainFrame, "NetOkur'un yeni sürümleri var:\n\n%s\n\nİndirilip kurulsun mu?" % satir):
		kur(gui.mainFrame, yeniler, "NetOkur güncelleme")


def _yerVar(ust, inecek):
	"""Whether the disk has room for the downloads; says so if not."""
	# One download is on the disk at a time and is unpacked next to the voices.
	boyutlar = [s.boyut for s in inecek if s.yerel is None] or [0]
	gerekli = max(boyutlar) + sum(s.boyut for s in inecek) * 6 // 5
	try:
		os.makedirs(ayarlar.DIS, exist_ok=True)
		bos = shutil.disk_usage(ayarlar.DIS).free
	except OSError:
		bos = gerekli
	if bos < gerekli:
		_hata(
			ust,
			"Diskte yeterli yer yok. Seçtikleriniz için en az %s boş yer gerekir; şu anda %s var. "
			"Daha azını seçin ya da yer açın." % (boyutYaz(gerekli), boyutYaz(bos)),
		)
		return False
	return True


def kur(ust, satirlar, baslik):
	"""Downloads (or moves) and installs the given packages in their window."""
	if not _yerVar(ust, satirlar):
		return
	gui.mainFrame.prePopup()
	KurulumPenceresi(gui.mainFrame, satirlar, baslik).Show()
	gui.mainFrame.postPopup()


# --- Voices installed as add-ons (NetOkur 2026.12): moved once into NetOkur's folder ---


def _klasorBoyutu(klasor):
	toplam = 0
	for kok, _d, dosyalar in os.walk(klasor):
		for d in dosyalar:
			try:
				toplam += os.path.getsize(os.path.join(kok, d))
			except OSError:
				pass
	return toplam


def tasinacaklar():
	"""The voice add-ons not yet moved: [Satir with yerel and eklenti]."""
	sonuc = []
	for eklenti, klasor in ayarlar.sesEklentileri():
		if getattr(eklenti, "isPendingRemove", False):
			continue
		s = Satir([eklenti.name, eklenti.version])
		s.ad = eklenti.manifest.get("summary") or eklenti.name
		s.yerel, s.eklenti = klasor, eklenti
		s.boyut = _klasorBoyutu(klasor)
		sonuc.append(s)
	return sonuc


def tasimayiSor():
	"""At NVDA's start, when voices are installed as add-ons: asked once for each version of
	the add-on; the engine package comes along when it is missing. True when it was asked."""
	tasinacak = tasinacaklar()
	if not tasinacak:
		return False
	surum = addonHandler.getCodeAddon().version
	if _durumOku().get("guncelleme", "tasima", fallback="") == surum:
		return False

	def calis():
		try:
			satirlar = listeyiAl()
		except Exception:
			log.debugWarning("NetOkur: paket listesi alınamadı", exc_info=True)
			satirlar = []
		wx.CallAfter(_tasimaSorusu, tasinacak, satirlar, surum)

	threading.Thread(target=calis, name="NetOkur taşıma", daemon=True).start()
	return True


def _tasimaSorusu(tasinacak, satirlar, surum):
	motor = _motorSatiri(satirlar)
	if motor is None and not ayarlar.motorVar():
		# Without the list the engine cannot come; asked again at the next start.
		return
	_durumYaz("tasima", surum)
	adlar = "\n".join(s.ad for s in tasinacak)
	metin = (
		"NetOkur'un bu sürümünde sesler ayrı eklentiler olarak değil, NetOkur'un kendi klasöründe durur. "
		"Kurulu sesleriniz oraya taşınsın mı?\n\n%s\n\n"
		"Sesler yeniden indirilmez, yalnızca bilgisayarınızda taşınır; eski ses eklentileri kaldırılır." % adlar
	)
	if motor is not None:
		metin += " NetOkur motoru da indirilir (%s); NetOkur onsuz konuşamaz." % boyutYaz(motor.boyut)
	if _sor(gui.mainFrame, metin):
		kur(gui.mainFrame, ([motor] if motor else []) + tasinacak, "NetOkur sesleri taşınıyor")


# --- The voice manager ---

_pencere = None


def ac():
	"""Opens the voice manager."""
	global _pencere
	if _pencere:
		_pencere.Raise()
		return
	gui.mainFrame.prePopup()
	_pencere = SesYoneticisi(gui.mainFrame)
	_pencere.Show()
	gui.mainFrame.postPopup()


class SesYoneticisi(wx.Dialog):
	def __init__(self, ust):
		super().__init__(ust, title="NetOkur ses yöneticisi")
		self._satirlar = []  # the lines shown, in the list's order
		self._tumu = []  # all lines of paketler.txt
		self._paketler = {}
		self._eklentiler = {}
		ana = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.durum = y.addItem(wx.StaticText(self, label="Ses listesi alınıyor, lütfen bekleyin."))
		self.liste = y.addLabeledControl(
			"&Sesler (kurmak ya da kaldırmak istediklerinizi boşluk tuşuyla seçin):",
			nvdaControls.CustomCheckListBox,
			choices=[],
			size=(520, 300),
		)
		self.liste.Bind(wx.EVT_CHECKLISTBOX, self._isaretDegisti)
		self.acilista = y.addItem(wx.CheckBox(self, label="Açılışta güncellemeleri &denetle (günde bir kez)"))
		self.acilista.SetValue(acilistaDenetle())
		self.acilista.Bind(wx.EVT_CHECKBOX, lambda o: _durumYaz("acilista", "1" if self.acilista.GetValue() else "0"))
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.indir = dugmeler.addButton(self, label="Seçili sesleri &indir ve kur")
		self.indir.Bind(wx.EVT_BUTTON, lambda o: self._indir())
		self.kaldir = dugmeler.addButton(self, label="Seçili kurulu sesleri &kaldır")
		self.kaldir.Bind(wx.EVT_BUTTON, lambda o: self._kaldir())
		kapat = dugmeler.addButton(self, id=wx.ID_CLOSE, label="Ka&pat")
		kapat.Bind(wx.EVT_BUTTON, lambda o: self.Close())
		y.addDialogDismissButtons(dugmeler)
		ana.Add(y.sizer, border=guiHelper.BORDER_FOR_DIALOGS, flag=wx.ALL)
		self.SetSizer(ana)
		ana.Fit(self)
		self.SetEscapeId(wx.ID_CLOSE)
		self.Bind(wx.EVT_CLOSE, self._kapaniyor)
		self.indir.Disable()
		self.kaldir.Disable()
		self.CentreOnScreen()
		self.liste.SetFocus()
		threading.Thread(target=self._listeyiAl, name="NetOkur ses listesi", daemon=True).start()

	def _kapaniyor(self, olay):
		global _pencere
		_pencere = None
		self.Destroy()

	def _listeyiAl(self):
		try:
			satirlar = listeyiAl()
		except Exception as e:
			log.debugWarning("NetOkur: ses listesi alınamadı", exc_info=True)
			wx.CallAfter(self._listeAlinamadi, e)
			return
		wx.CallAfter(self._doldur, satirlar)

	def _listeAlinamadi(self, hata):
		if not self:
			return
		# Without the list, the installed voices can still be removed.
		if ayarlar.kuruluSesPaketleri() or ayarlar.sesEklentileri():
			self._doldur([])
			return
		_hata(self, "Ses listesi alınamadı. İnternet bağlantınızı denetleyip yeniden deneyin.\n\n%s" % hata)
		self.Close()

	def _doldur(self, satirlar):
		if not self:
			return
		self._tumu = satirlar
		self._paketler = kurulu()
		self._eklentiler = {e.name: e for e, k in ayarlar.sesEklentileri()}
		# The engine package is not a voice: it comes by itself with the first one.
		indirilebilir = [s for s in satirlar if s.indirilebilir and s.kod != MOTOR]
		gosterilen = list(indirilebilir)
		# Installed voices missing from the list (no list, or an older one) can still be removed.
		bilinen = {s.kod for s in gosterilen}
		for kod, (surum, klasor) in ayarlar.kuruluSesPaketleri().items():
			if kod not in bilinen:
				t = Satir([kod, surum])
				t.ad = self._bilgiAdi(klasor) or kod
				gosterilen.append(t)
				bilinen.add(kod)
		for ad, e in self._eklentiler.items():
			if ad not in bilinen:
				t = Satir([ad, e.version])
				t.ad = e.manifest.get("summary") or ad
				gosterilen.append(t)
		self._satirlar = gosterilen
		if not gosterilen:
			_bilgi(self, "Şu anda indirilebilecek ses bulunamadı. İnternet bağlantınızı denetleyip yeniden deneyin.")
			self.Close()
			return
		self.liste.Set([self._metin(s) for s in gosterilen])
		self.liste.SetSelection(0)
		self._dugmeleriYaz()
		if indirilebilir:
			self.durum.SetLabel("Seslerin yanında boyutları ve bilgisayarınızdaki durumları yazar.")
			ui.message("%d ses listelendi." % len(gosterilen))
		else:
			self.durum.SetLabel("Ses listesi alınamadı; yalnızca kurulu sesler gösteriliyor. Bunları kaldırabilirsiniz.")
			ui.message(self.durum.GetLabel())
		self.Fit()

	@staticmethod
	def _bilgiAdi(klasor):
		ini = configparser.ConfigParser(interpolation=None)
		try:
			ini.read(os.path.join(klasor, "bilgi.ini"), encoding="utf-8")
			return ini.get("ses", "ad")
		except (configparser.Error, OSError):
			return None

	def _metin(self, s):
		e = self._eklentiler.get(s.kod)
		if s.kod in self._paketler:
			if s.surum and karsilastir(s.surum, self._paketler[s.kod]) > 0:
				hal = "yeni sürümü var, sizdeki %s" % self._paketler[s.kod]
			else:
				hal = "kurulu"
		elif e is not None:
			if getattr(e, "isPendingRemove", False):
				hal = "NVDA yeniden başlatılınca kaldırılacak"
			else:
				hal = "ses eklentisi olarak kurulu"
		else:
			hal = "kurulu değil"
		return "%s, %s%s" % (s.ad or s.kod, (boyutYaz(s.boyut) + ", ") if s.indirilebilir else "", hal)

	def _isaretDegisti(self, olay):
		# CustomCheckListBox tells NVDA about the new state in its own handler, so the event goes on.
		olay.Skip()
		self._dugmeleriYaz()

	def _secili(self):
		return [self._satirlar[i] for i in range(self.liste.GetCount()) if self.liste.IsChecked(i)]

	def _inecek(self):
		"""The chosen voices to install (not installed, or a newer version), and the engine
		package before them when it has to come. A voice installed as an add-on is moved
		from the computer instead of downloaded."""
		tasinacak = {t.kod: t for t in tasinacaklar()}
		sesler = []
		for s in self._secili():
			if s.kod in self._paketler:
				if s.indirilebilir and karsilastir(s.surum, self._paketler[s.kod]) > 0:
					sesler.append(s)
			elif s.kod in tasinacak:
				sesler.append(tasinacak[s.kod])
			elif s.indirilebilir:
				sesler.append(s)
		motor = _motorSatiri(self._tumu) if sesler else None
		return sesler, motor

	def _kaldirilabilir(self, s):
		e = self._eklentiler.get(s.kod)
		return s.kod in self._paketler or (e is not None and not getattr(e, "isPendingRemove", False))

	def _dugmeleriYaz(self):
		sesler, motor = self._inecek()
		# What is downloaded; a moved voice is already on the computer.
		toplam = sum(s.boyut for s in sesler if s.yerel is None) + (motor.boyut if motor else 0)
		self.indir.Enable(bool(sesler))
		self.indir.SetLabel(
			"Seçili %d sesi &indir ve kur (toplam %s%s)" % (
				len(sesler), boyutYaz(toplam), ", NetOkur motoru dahil" if motor else ""
			)
			if sesler else "Seçili sesleri &indir ve kur"
		)
		kaldirilacak = [s for s in self._secili() if self._kaldirilabilir(s)]
		self.kaldir.Enable(bool(kaldirilacak))
		self.kaldir.SetLabel(
			"Seçili %d kurulu sesi &kaldır" % len(kaldirilacak) if kaldirilacak else "Seçili kurulu sesleri &kaldır"
		)
		self.Layout()

	def _indir(self):
		sesler, motor = self._inecek()
		if not sesler:
			return
		if motor is None and not ayarlar.motorVar():
			_hata(self, "NetOkur motoru şu anda indirilemiyor; sesler onsuz konuşamaz. Biraz sonra yeniden deneyin.")
			return
		inecek = ([motor] if motor else []) + sesler
		if not _yerVar(self, inecek):
			return
		self.Hide()
		KurulumPenceresi(gui.mainFrame, inecek, "NetOkur ses yöneticisi").Show()
		self.Close()

	def _kaldir(self):
		kaldirilacak = [s for s in self._secili() if self._kaldirilabilir(s)]
		if not kaldirilacak:
			return
		metin = "Şu sesler kaldırılacak:\n%s\n" % "\n".join(s.ad or s.kod for s in kaldirilacak)
		kalan = [
			k for k in set(self._paketler) | {a for a, e in self._eklentiler.items() if not getattr(e, "isPendingRemove", False)}
			if k != MOTOR and k not in {s.kod for s in kaldirilacak}
		]
		if not kalan:
			metin += "\nBu sesler kaldırılınca hiç NetOkur sesi kalmayacak; NVDA başka bir sentezleyiciyle konuşur.\n"
		metin += "\nSesler kaldırılsın mı?"
		if gui.messageBox(metin, "NetOkur", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
			return
		olmayan = []
		eklentiKaldirildi = False
		for s in kaldirilacak:
			try:
				if s.kod in self._paketler:
					_paketiKaldir(s.kod)
				else:
					self._eklentiler[s.kod].requestRemove()
					eklentiKaldirildi = True
			except Exception:
				log.error("NetOkur: %s kaldırılamadı", s.kod, exc_info=True)
				olmayan.append(s.ad or s.kod)
		self.Close()
		if olmayan:
			_hata(gui.mainFrame, "Kaldırılamayan sesler:\n%s" % "\n".join(olmayan))
		if len(olmayan) < len(kaldirilacak):
			wx.CallAfter(_degisti, False, eklentiKaldirildi)


def _paketiKaldir(kod):
	"""Removes an installed voice; one still open keeps its .sil file and goes at the next start."""
	klasor = os.path.join(ayarlar.SES_KOKU, kod)
	sil = os.path.join(klasor, ayarlar.SIL)
	# Marked first: the synthesizer, loaded again, leaves it out and lets go of its files.
	with open(sil, "w"):
		pass
	surucu = synthDriverHandler.getSynth()
	if surucu is not None and surucu.name == "netokur" and not synthDriverHandler.setSynth("netokur"):
		synthDriverHandler.setSynth("auto")
	shutil.rmtree(klasor, ignore_errors=True)
	if os.path.isdir(klasor):
		with open(sil, "w"):
			pass


def _sesi(kimlik):
	"""The voice of an installed package (ayarlar.SesBilgisi), or None."""
	paket = ayarlar.kuruluSesPaketleri().get(kimlik) if kimlik else None
	return ayarlar._sesOku(os.path.join(paket[1], "bilgi.ini")) if paket else None


def _degisti(motorYenilendi, eklentiKaldirildi, kurulan=(), ilkSes=None):
	"""After voices were installed, moved or removed: NVDA speaks with them at once. kurulan:
	the names of what was installed, said in a window at the very end; ilkSes: the package
	id of the first voice installed, which NVDA speaks with when it turns to NetOkur."""
	if kurulan:
		adlar = kurulan[0] if len(kurulan) == 1 else "%s ve %s" % (", ".join(kurulan[:-1]), kurulan[-1])
		basari = "%s NVDA'nıza başarıyla kuruldu." % adlar
	else:
		basari = ""
	for geri in degisince:
		try:
			geri()
		except Exception:
			log.error("NetOkur: menü yenilenemedi", exc_info=True)
	if motorYenilendi and katman._katman is not None:
		# The old engine is loaded in NVDA; the new one is used from the next start.
		# The restart is the last step, so the success is said in its question.
		on = basari + "\n\n" if basari else ""
		if _sor(gui.mainFrame, on + "NetOkur motorunun yeni sürümü NVDA yeniden başlatılınca kullanılır. NVDA şimdi yeniden başlatılsın mı?"):
			core.restart()
		return
	ayarlar.motoruBul()
	surucu = synthDriverHandler.getSynth()
	if surucu is not None and surucu.name == "netokur":
		# Loaded again, so the voice list has the new voices.
		if not synthDriverHandler.setSynth("netokur"):
			synthDriverHandler.setSynth("auto")
	elif kurulan and ayarlar.sesleriBul():
		ses = _sesi(ilkSes)
		if _sor(gui.mainFrame, "NVDA şimdi %s ile konuşsun mu?" % (ses.ad if ses else "NetOkur")):
			if synthDriverHandler.setSynth("netokur") and ses is not None:
				# Otherwise NVDA takes the voice NetOkur last spoke with.
				surucu = synthDriverHandler.getSynth()
				if ses.kod in surucu.availableVoices:
					surucu.voice = ses.kod
					surucu.saveSettings()
	if basari:
		_bilgi(gui.mainFrame, basari)
	if eklentiKaldirildi:
		from gui import addonGui

		addonGui.promptUserForRestart()


class KurulumPenceresi(wx.Dialog):
	"""Downloads (or moves) and installs the chosen packages one by one; NVDA speaks the
	progress bar itself. İptal stops the download at once and deletes the partial file."""

	def __init__(self, ust, satirlar, baslik):
		super().__init__(ust, title=baslik)
		self._satirlar = satirlar
		self._iptal = threading.Event()
		self._bitti = False
		self._ilkSes = None  # the first voice installed: NVDA speaks with it when it turns to NetOkur
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.durum = y.addItem(wx.StaticText(self, label="", size=(480, -1)))
		# addLabeledControl does not take a wx.Gauge.
		self.ilerleme = y.addItem(wx.Gauge(self, range=100, size=(480, -1)))
		self.iptal = y.addItem(wx.Button(self, id=wx.ID_CANCEL, label="İptal"))
		self.iptal.Bind(wx.EVT_BUTTON, lambda o: self._iptalEt())
		ana = wx.BoxSizer(wx.VERTICAL)
		ana.Add(y.sizer, border=guiHelper.BORDER_FOR_DIALOGS, flag=wx.ALL)
		self.SetSizer(ana)
		ana.Fit(self)
		self.Bind(wx.EVT_CLOSE, self._kapaniyor)
		self.CentreOnScreen()
		self.iptal.SetFocus()
		threading.Thread(target=self._calis, name="NetOkur ses kurulumu", daemon=True).start()

	def _kapaniyor(self, olay):
		if not self._bitti:
			self._iptalEt()
			olay.Veto()
			return
		self.Destroy()

	def _iptalEt(self):
		if self._iptal.is_set():
			return
		self._iptal.set()
		self.iptal.Disable()
		self._yaz("İptal ediliyor. Kurulmakta olan varsa o bitince durulacak.")

	def _yaz(self, metin):
		if self:
			self.durum.SetLabel(metin)
		ui.message(metin)

	def _calis(self):
		kurulan, olmayan, eklentiler = [], [], []
		motorYenilendi = False
		os.makedirs(GECICI, exist_ok=True)
		# The engine package coming with voices is not named: it is part of installing them.
		sesler = [s for s in self._satirlar if s.kod != MOTOR]
		sessiz = bool(sesler)
		n = 0
		for s in self._satirlar:
			if self._iptal.is_set():
				break
			gizli = sessiz and s.kod == MOTOR
			if not gizli:
				n += 1
			toplam = len(sesler) if sessiz else len(self._satirlar)
			sira = " (%d / %d)" % (n, toplam) if toplam > 1 else ""
			ad = _ad(s)
			wx.CallAfter(self.ilerleme.SetValue, 0)
			try:
				if s.yerel is not None:
					wx.CallAfter(self._yaz, "%s taşınıyor%s." % (ad, sira))
					_yerlestir(s, lambda hedef: shutil.copytree(s.yerel, hedef))
					eklentiler.append(s.eklenti)
				else:
					dosya = os.path.join(GECICI, s.adres.rsplit("/", 1)[-1])
					if gizli:
						wx.CallAfter(self._yaz, "Hazırlanıyor.")
					else:
						wx.CallAfter(self._yaz, "%s indiriliyor%s, %s." % (ad, sira, boyutYaz(s.boyut)))
					try:
						self._indir(s, dosya)
						if not gizli:
							wx.CallAfter(self._yaz, "%s kuruluyor%s." % (ad, sira))
						_yerlestir(s, lambda hedef: _ac(dosya, hedef, s.kod == MOTOR))
					finally:
						_sil(dosya)
			except _Iptal:
				break
			except Exception as e:
				log.error("NetOkur: %s kurulamadı", s.kod, exc_info=True)
				olmayan.append("%s: %s" % (ad, e))
				if s.kod == MOTOR:
					# The voices cannot speak without it.
					break
				continue
			wx.CallAfter(self.ilerleme.SetValue, 100)
			if not gizli:
				kurulan.append(ad)
			if s.kod != MOTOR and self._ilkSes is None:
				self._ilkSes = s.kod
			motorYenilendi = motorYenilendi or s.kod == MOTOR
		geciciyiTemizle()
		wx.CallAfter(self._bitir, kurulan, olmayan, eklentiler, motorYenilendi)

	def _indir(self, s, dosya):
		istek = urllib.request.Request(s.adres, headers={"User-Agent": "NetOkur"})
		ozet = hashlib.sha256()
		toplam = 0
		with urllib.request.urlopen(istek, timeout=30) as yanit, open(dosya, "wb") as cikis:
			while True:
				if self._iptal.is_set():
					raise _Iptal()
				parca = yanit.read(1 << 20)
				if not parca:
					break
				cikis.write(parca)
				ozet.update(parca)
				toplam += len(parca)
				wx.CallAfter(self.ilerleme.SetValue, min(100, toplam * 100 // s.boyut))
		if toplam != s.boyut:
			raise IOError("dosya eksik indi, yeniden deneyin.")
		if ozet.hexdigest() != s.sha:
			raise IOError("indirilen dosya doğrulanamadı, yeniden deneyin.")

	def _bitir(self, kurulan, olmayan, eklentiler, motorYenilendi):
		self._bitti = True
		# The moved voices' add-ons go at NVDA's next start; until then the moved copy is used.
		for e in eklentiler:
			try:
				e.requestRemove()
			except Exception:
				log.error("NetOkur: %s eklentisi kaldırılamadı", e.name, exc_info=True)
		ozet = []
		if kurulan:
			ozet.append("Kurulan: " + ", ".join(kurulan) + ".")
		if olmayan:
			ozet.append("Kurulamayanlar:\n" + "\n".join(olmayan))
		if self._iptal.is_set():
			ozet.append("İptal ettiğiniz için kalanlar kurulmadı.")
		metin = "\n\n".join(ozet) or "Hiçbir şey kurulmadı."
		if self:
			self.Destroy()
		if olmayan:
			_hata(gui.mainFrame, metin)
		elif self._iptal.is_set() or not kurulan:
			_bilgi(gui.mainFrame, metin)
		else:
			# All went well: said in one window at the very end, after what comes next.
			wx.CallAfter(_degisti, motorYenilendi, False, kurulan, self._ilkSes)
			return
		if kurulan or motorYenilendi:
			wx.CallAfter(_degisti, motorYenilendi, False, (), self._ilkSes)


def _yerlestir(s, doldur):
	"""Fills <root>\\<version>.yeni and then renames it, so a half-made folder is never used."""
	kok = ayarlar.MOTOR_KOKU if s.kod == MOTOR else os.path.join(ayarlar.SES_KOKU, s.kod)
	hedef = os.path.join(kok, s.surum)
	yeni = hedef + ".yeni"
	shutil.rmtree(yeni, ignore_errors=True)
	os.makedirs(kok, exist_ok=True)
	doldur(yeni)
	if not os.path.isfile(os.path.join(yeni, "katman", "netokur.dll") if s.kod == MOTOR else os.path.join(yeni, "bilgi.ini")):
		shutil.rmtree(yeni, ignore_errors=True)
		raise IOError("paketin içeriği beklenen gibi değil.")
	if os.path.isdir(hedef):
		# The same version again (a removed voice brought back): the files are the same.
		shutil.rmtree(hedef, ignore_errors=True)
	if os.path.isdir(hedef):
		shutil.rmtree(yeni, ignore_errors=True)
	else:
		os.replace(yeni, hedef)
	_sil(os.path.join(kok, ayarlar.SIL))


def _ac(dosya, hedef, motor):
	"""Unpacks the engine package whole, or the ses folder of a voice's .nvda-addon file."""
	kok = os.path.abspath(hedef)
	with zipfile.ZipFile(dosya) as z:
		for girdi in z.infolist():
			ad = girdi.filename.replace("\\", "/")
			if not motor:
				if not ad.startswith("ses/"):
					continue
				ad = ad[4:]
			if not ad or ad.endswith("/"):
				continue
			yol = os.path.abspath(os.path.join(kok, *ad.split("/")))
			if not yol.startswith(kok + os.sep):
				raise IOError("pakette geçersiz bir dosya adı var.")
			os.makedirs(os.path.dirname(yol), exist_ok=True)
			with z.open(girdi) as g, open(yol, "wb") as c:
				shutil.copyfileobj(g, c, 1 << 20)


class _Iptal(Exception):
	pass


def _sil(dosya):
	try:
		os.remove(dosya)
	except OSError:
		pass
