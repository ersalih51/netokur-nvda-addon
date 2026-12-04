# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the Dosya Okur window of the NetOkur menu, as the Dosya Okur tab of
# the NetOkur program. It reads a document into MP3 files with a chosen voice, speed and
# level. The reading runs in the background: the window can be closed meanwhile and
# opened again from the menu. Its settings are kept in the add-on's own Ayarlar.ini.

import ctypes
import os
import subprocess
import threading

import api
import config
import gui
import nvwave
import ui
import wx
from gui import guiHelper
from logHandler import log

from synthDrivers.netokur import ayarlar, belge as belgeModulu, okuma as okumaModulu

from .ortak import _bilgi, _hata, _sayi, _sor

BOLMELER = (("yok", "Bölmeden tek dosya"), ("sure", "Süreye göre böl"), ("sayfa", "Sayfaya göre böl"))
YERLER = (("paragraf", "Paragraf sonunda"), ("cumle", "Cümle sonunda"), ("tam", "Tam yerinde"))
OZEL_HAZIR = "Özel ayar"


def belgelerKlasoru():
	"""Windows' Documents folder (FOLDERID_Documents), wherever it has been moved."""
	from .gezgin import _bilinenKlasor

	return _bilinenKlasor("FDD39AD0-238F-46AF-ADB4-6C85480369C7") or os.path.join(os.path.expanduser("~"), "Documents")


BITINCE = (("yok", "Hiçbir şey yapma"), ("uyku", "Bilgisayarı uyku moduna al"), ("kapat", "Bilgisayarı kapat"))


def varsayilanOkuma():
	"""An Okuma with Dosya Okur's saved settings (for Dinle, when the window was not opened)."""
	sesler = ayarlar.sesleriBul()
	a = ayarlar.Ayarlar()
	ses = sesler.get(a.dosyaOkur("ses", "")) or next(iter(sesler.values()), None)
	if ses is None:
		return None
	o = okumaModulu.Okuma()
	o.ses = ses
	for alan, varsayilan in (
		("hiz", 0), ("ekHiz", 100), ("duzey", 100), ("perde", 50), ("tiz", 0), ("bas", 0), ("yanki", 0),
		("cumleArasi", okumaModulu.VARSAYILAN_CUMLE_ARASI), ("paragrafArasi", okumaModulu.VARSAYILAN_PARAGRAF_ARASI),
	):
		setattr(o, alan, a.dosyaOkur(alan, varsayilan))
	return o


def gucIslemi(islem):
	if islem == "uyku":
		# Sleep, not hibernation; wake-up events stay allowed.
		if not ctypes.windll.powrprof.SetSuspendState(False, False, False):
			raise ctypes.WinError()
	elif islem == "kapat":
		subprocess.Popen(["shutdown.exe", "/s", "/t", "0"], creationflags=0x08000000)  # CREATE_NO_WINDOW


class GeriSayim(wx.Dialog):
	"""A minute's countdown before the computer is put to sleep or shut down, with a focused
	İptal button (Enter, Space or Escape cancels). Said again ten seconds before."""

	SURE = 60

	def __init__(self, ust, islem, neden):
		super().__init__(ust, title="NetOkur", style=wx.DEFAULT_DIALOG_STYLE | wx.STAY_ON_TOP)
		self.islem, self.neden, self.kalan = islem, neden, self.SURE
		ana = wx.BoxSizer(wx.VERTICAL)
		self.metin = wx.StaticText(self, label=self._yazi())
		self.metin.Wrap(420)
		ana.Add(self.metin, flag=wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		iptal = wx.Button(self, id=wx.ID_CANCEL, label="İptal")
		ana.Add(iptal, flag=wx.ALIGN_RIGHT | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		ana.Fit(self)
		self.CentreOnScreen()
		iptal.SetDefault()
		iptal.SetFocus()
		self.saat = wx.Timer(self)
		self.Bind(wx.EVT_TIMER, self._tik, self.saat)
		self.saat.Start(1000)

	def _yazi(self):
		eylem = "uyku moduna alınacak" if self.islem == "uyku" else "kapatılacak"
		return "%s Bilgisayar %d saniye sonra %s. Vazgeçmek için İptal düğmesine basın." % (self.neden, self.kalan, eylem)

	def _tik(self, olay):
		self.kalan -= 1
		if self.kalan <= 0:
			self.saat.Stop()
			self.EndModal(wx.ID_OK)
			return
		self.metin.SetLabel(self._yazi())
		self.metin.Wrap(420)
		self.Layout()
		if self.kalan == 10:
			ui.message(self._yazi())

	def Destroy(self):
		self.saat.Stop()
		return super().Destroy()


class HazirAyarSecimi:
	"""The preset choice next to treble, bass and reverb boxes: choosing a preset fills the
	boxes; changing a box shows the matching preset, or Özel ayar. Presets made here are
	the same as those of the Konuşma tab, and are kept at once."""

	def __init__(self, ust, yardimci, tiz, bas, yanki):
		self.ust = ust
		self.kutular = (tiz, bas, yanki)
		self.kutu = yardimci.addLabeledControl("Hazır ayar seçimi:", wx.Choice, choices=[])
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.olustur = dugmeler.addButton(ust, label="Hazır ayar oluştur...")
		self.cikar = dugmeler.addButton(ust, label="Hazır ayarı çıkar")
		yardimci.addItem(dugmeler)
		self.kutu.Bind(wx.EVT_CHOICE, self.secildi)
		self.olustur.Bind(wx.EVT_BUTTON, self.yeni)
		self.cikar.Bind(wx.EVT_BUTTON, self.sil)
		for k in self.kutular:
			k.Bind(wx.EVT_SPINCTRL, self._degisti)
			k.Bind(wx.EVT_TEXT, self._degisti)
		self.doldur()

	def doldur(self):
		self.hazirlar = ayarlar.Ayarlar().hazirlar()
		self.kutu.Set(["%s (tiz %d, bas %d, yankı %d)" % h[:4] for h in self.hazirlar] + [OZEL_HAZIR])
		self.eslestir()

	def _degisti(self, olay):
		olay.Skip()
		self.eslestir()

	def eslestir(self):
		deger = tuple(k.GetValue() for k in self.kutular)
		i = next((i for i, h in enumerate(self.hazirlar) if tuple(h[1:4]) == deger), len(self.hazirlar))
		self.kutu.SetSelection(i)
		self.cikar.Enable(i < len(self.hazirlar) and not self.hazirlar[i][4])

	def secildi(self, olay):
		i = self.kutu.GetSelection()
		if 0 <= i < len(self.hazirlar):
			for k, v in zip(self.kutular, self.hazirlar[i][1:4]):
				k.SetValue(v)
		self.eslestir()

	def yeni(self, olay):
		with wx.TextEntryDialog(self.ust, "Hazır ayarın adı:", "Hazır ayar oluştur") as d:
			if d.ShowModal() != wx.ID_OK:
				return
			ad = d.GetValue().strip()
		if not ad:
			return
		if any(h[0].lower() == ad.lower() and h[4] for h in self.hazirlar):
			_hata(self.ust, "Bu ad yerleşik bir hazır ayarın adı. Başka bir ad yazın.")
			return
		a = ayarlar.Ayarlar()
		a.hazirKoy(ad, *(k.GetValue() for k in self.kutular))
		self._kaydet(a)
		self.kutu.SetFocus()

	def sil(self, olay):
		i = self.kutu.GetSelection()
		if not 0 <= i < len(self.hazirlar) or self.hazirlar[i][4]:
			return
		a = ayarlar.Ayarlar()
		a.hazirSil(self.hazirlar[i][0])
		self._kaydet(a)
		self.kutu.SetFocus()

	def _kaydet(self, a):
		try:
			a.kaydet()
		except OSError:
			log.error("NetOkur: hazır ayar kaydedilemedi", exc_info=True)
			_hata(self.ust, "Hazır ayar kaydedilemedi.")
		self.doldur()


class DosyaOkurPenceresi(wx.Dialog):
	def __init__(self, ust):
		super().__init__(ust, title="NetOkur Dosya Okur")
		self.sesler = ayarlar.sesleriBul()
		self.belge = None
		self.belgeler = None  # several documents chosen at once; each is read under its own name
		self.okuma = None     # an Okuma, or a Kuyruk for several documents
		self._sonDuyuru = -1
		self._oynatici = None
		a = ayarlar.Ayarlar()

		ana = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.dosya = y.addLabeledControl("Dosya:", wx.TextCtrl, style=wx.TE_READONLY, size=(420, -1))
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.secD = dugmeler.addButton(self, label="Dosya seç...")
		self.panoD = dugmeler.addButton(self, label="Panodaki metni al")
		y.addItem(dugmeler)
		self.belgeBilgisi = y.addItem(wx.StaticText(self, label="Okutmak istediğiniz belgeyi seçin."))
		self.ses = y.addLabeledControl("Okuyacak ses:", wx.Choice, choices=[s.ad for s in self.sesler.values()])
		kodlar = list(self.sesler)
		kayitli = a.dosyaOkur("ses", "")
		self.ses.SetSelection(kodlar.index(kayitli) if kayitli in kodlar else 0 if kodlar else -1)
		self.hiz = _sayi(y, "Hız (-10 ile 10 arası):", -10, 10, a.dosyaOkur("hiz", 0))
		self.ekHiz = _sayi(y, "Ek hız (yüzde, 100 kapalı):", 100, 400, a.dosyaOkur("ekHiz", 100), 5)
		self.duzey = _sayi(y, "Ses düzeyi (0 ile 100 arası):", 0, 100, a.dosyaOkur("duzey", 100), 5)
		self.perde = _sayi(y, "Perde (0 ile 100 arası):", 0, 100, a.dosyaOkur("perde", 50), 5)
		self.tiz = _sayi(y, "Tiz (-12 ile 12 arası, 0 sesin kendisi):", -12, 12, a.dosyaOkur("tiz", 0))
		self.bas = _sayi(y, "Bas (-12 ile 12 arası, 0 sesin kendisi):", -12, 12, a.dosyaOkur("bas", 0))
		self.yanki = _sayi(y, "Yankı (0 ile 100 arası, 0 kapalı):", 0, 100, a.dosyaOkur("yanki", 0), 5)
		self.hazir = HazirAyarSecimi(self, y, self.tiz, self.bas, self.yanki)
		self.cumleArasi = _sayi(
			y, "Cümle arası duraklama (milisaniye):", 0, 3000, a.dosyaOkur("cumleArasi", okumaModulu.VARSAYILAN_CUMLE_ARASI), 50
		)
		self.paragrafArasi = _sayi(
			y, "Paragraf arası duraklama (milisaniye):", 0, 5000, a.dosyaOkur("paragrafArasi", okumaModulu.VARSAYILAN_PARAGRAF_ARASI), 50
		)
		self.kalite = y.addLabeledControl(
			"MP3 kalitesi:", wx.Choice, choices=["%d kbps%s" % (k, " (önerilen)" if k == 64 else "") for k in okumaModulu.KALITELER]
		)
		kalite = a.dosyaOkur("kalite", 64)
		self.kalite.SetSelection(okumaModulu.KALITELER.index(kalite) if kalite in okumaModulu.KALITELER else 2)
		self.bolme = y.addItem(wx.RadioBox(self, label="Bölme", choices=[b[1] for b in BOLMELER], majorDimension=1, style=wx.RA_SPECIFY_COLS))
		self.dakika = _sayi(y, "Her dosyanın süresi (dakika):", 1, 600, 60, 5)
		self.sayfa = _sayi(y, "Her dosyadaki sayfa sayısı:", 1, 1000, 10)
		self.yer = y.addLabeledControl("Bölme yeri:", wx.Choice, choices=[x[1] for x in YERLER])
		self.yer.SetSelection(0)
		self.klasor = y.addLabeledControl("Kayıt klasörü:", wx.TextCtrl, size=(420, -1))
		# Empty until a document is opened: then its own folder, unless the user chose a
		# folder (with Gözat, by typing one, or as the default).
		kayitli = a.dosyaOkur("klasor", "")
		self.klasorSecildi = bool(kayitli)
		self.klasor.ChangeValue(kayitli)
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.gozatD = dugmeler.addButton(self, label="Klasöre gözat...")
		y.addItem(dugmeler)
		self.dosyaAdi = y.addLabeledControl("MP3 dosya adı:", wx.TextCtrl, size=(320, -1))
		self.etiket = y.addItem(wx.CheckBox(self, label="Müzik çalarlar için etiket yaz (kitap adı, okuyan ses, sıra numarası)"))
		self.etiket.SetValue(a.dosyaOkur("etiketle", True))
		self.baslikAtla = y.addItem(wx.CheckBox(self, label="PDF'lerde her sayfada tekrar eden başlığı ve sayfa numarasını atla"))
		self.baslikAtla.SetValue(a.dosyaOkur("baslikAtla", True))
		# For one reading only: it goes back to Hiçbir şey yapma once used.
		self.bitince = y.addLabeledControl("Okuma bitince:", wx.Choice, choices=[x[1] for x in BITINCE])
		self.bitince.SetSelection(0)
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.baslatD = dugmeler.addButton(self, label="MP3 dosyasına oku")
		self.iptalD = dugmeler.addButton(self, label="İptal")
		self.dinleD = dugmeler.addButton(self, label="Dinle")
		self.varsayilanD = dugmeler.addButton(self, label="Bu ayarları varsayılan yap")
		y.addItem(dugmeler)
		# NVDA's layout helper does not take a progress bar as a labelled control, and a
		# label of its own would be read with the window's text when it opens: the bar is
		# named itself and is read only when reached.
		self.ilerleme = y.addItem(wx.Gauge(self, range=100, size=(420, -1)))
		self.ilerleme.SetLabel("İlerleme")
		self.durum = y.addItem(wx.StaticText(self, label=""))
		ana.Add(y.sizer, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		ana.Add(self.CreateButtonSizer(wx.CLOSE), flag=wx.ALIGN_RIGHT | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		ana.Fit(self)
		self.CentreOnScreen()
		self.SetEscapeId(wx.ID_CLOSE)

		self.secD.Bind(wx.EVT_BUTTON, lambda o: self.dosyaSec())
		self.panoD.Bind(wx.EVT_BUTTON, lambda o: self.panodanAl())
		self.gozatD.Bind(wx.EVT_BUTTON, lambda o: self.klasorSec())
		self.baslatD.Bind(wx.EVT_BUTTON, lambda o: self.baslat())
		self.iptalD.Bind(wx.EVT_BUTTON, lambda o: self.iptalEt())
		self.dinleD.Bind(wx.EVT_BUTTON, lambda o: self.dinle())
		self.varsayilanD.Bind(wx.EVT_BUTTON, lambda o: self.varsayilanYap())
		self.bolme.Bind(wx.EVT_RADIOBOX, lambda o: self.etkinlik())
		self.baslikAtla.Bind(wx.EVT_CHECKBOX, lambda o: self._baslikAtlaDegisti())
		# Only the user's own changes come here; the window fills the box with ChangeValue.
		self.klasor.Bind(wx.EVT_TEXT, self._klasorDegisti)
		self.Bind(wx.EVT_BUTTON, lambda o: self.Hide(), id=wx.ID_CLOSE)
		self.Bind(wx.EVT_CLOSE, lambda o: self.Hide())
		self.Bind(wx.EVT_CHAR_HOOK, self.tus)
		self.baslatD.Disable()
		self.iptalD.Disable()
		self.etkinlik()
		self.secD.SetFocus()

	def tus(self, olay):
		# The number boxes' Page Up, Page Down, Home and End (see SayiKutusu).
		from .ortak import SayiKutusu

		odak = wx.Window.FindFocus()
		while odak is not None and not isinstance(odak, SayiKutusu) and odak is not self:
			odak = odak.GetParent()
		if isinstance(odak, SayiKutusu) and not olay.HasAnyModifiers() and odak.tus(olay.GetKeyCode()):
			if odak is self.tiz or odak is self.bas or odak is self.yanki:
				self.hazir.eslestir()
			return
		olay.Skip()

	@property
	def calisiyor(self):
		return self.okuma is not None and self.okuma.calisiyor

	def etkinlik(self):
		bos = not self.calisiyor
		bolme = BOLMELER[self.bolme.GetSelection()][0]
		sayfali = self.belge is None or self.belge.bolumlu
		# Several documents: each gets its own name.
		self.dosyaAdi.Enable(self.belgeler is None)
		self.bolme.EnableItem(2, sayfali and bos)
		if not sayfali and bolme == "sayfa":
			self.bolme.SetSelection(0)
			bolme = "yok"
		self.bolme.SetString(2,"Bölümlere göre böl" if self.belge is not None and self.belge.bolumAdi == "bölüm" else "Sayfaya göre böl")
		self.dakika.Enable(bolme == "sure" and bos)
		self.sayfa.Enable(bolme == "sayfa" and bos)
		self.yer.Enable(bolme != "yok" and bos)

	# --- the document ---

	def dosyaSec(self):
		if self.calisiyor:
			return
		with wx.FileDialog(
			self, "Okunacak belgeyi seçin (birden çok belge de seçebilirsiniz)", wildcard=belgeModulu.SUZGEC,
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE,
		) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yollar = d.GetPaths()
		self.belgeleriAc(yollar)

	def belgeleriAc(self, yollar):
		"""One or more documents (from Dosya seç or the shortcut in File Explorer)."""
		if self.calisiyor or not yollar:
			return
		if len(yollar) == 1:
			self.ac(yollar[0])
		else:
			self.topluAc(yollar)

	def hizliOku(self, yollar):
		"""The shortcut in File Explorer: the selected documents are read at once with the
		settings the window has (the defaults, after NVDA starts). Asked only when needed:
		files of the same name, or a reading that stopped before."""
		if self.calisiyor:
			ui.message("Dosya Okur şu anda okuyor. Okuma bitince ya da iptal edince yeniden deneyin.")
			return
		ses = self._seciliSes()
		if ses is None:
			_hata(self, "Kurulu NetOkur sesi yok.")
			return
		self.topluAc(yollar, duyur=False)
		self.topluBaslat(ses)

	def topluAc(self, yollar, duyur=True):
		self.belge = None
		self.belgeler = list(yollar)
		self.dosya.SetValue(yollar[0] if len(yollar) == 1 else "%d belge: %s" % (len(yollar), ", ".join(os.path.basename(y) for y in yollar)))
		self.dosyaAdi.SetValue("")
		if not self.klasorSecildi:
			# Each document's MP3 goes into its own folder; shown when they share one.
			klasorler = {os.path.dirname(y) for y in yollar}
			self.klasor.ChangeValue(klasorler.pop() if len(klasorler) == 1 else "")
		self.baslatD.Enable()
		self.etkinlik()
		if len(yollar) == 1:
			metin = "%s seçildi; kendi adıyla kayıt klasörüne okunacak." % os.path.basename(yollar[0])
		else:
			metin = "%d belge seçildi. Hepsi aynı ayarlarla, sırayla ve her biri kendi adıyla %s okunacak." % (
				len(yollar), "kayıt klasörüne" if self.klasorSecildi else "kendi klasörüne"
			)
		self._bilgiGoster(metin, duyur=duyur)

	def ac(self, yol):
		self.belgeler = None
		self.dosya.SetValue(yol)
		if not self.klasorSecildi:
			self.klasor.ChangeValue(os.path.dirname(yol))
		self.dosyaAdi.SetValue(os.path.splitext(os.path.basename(yol))[0])
		self.belge = None
		self.baslatD.Disable()
		self._bilgiGoster("Belge açılıyor...")

		atla = self.baslikAtla.GetValue()

		def ac():
			try:
				# Recognising scanned pages takes a while; the page reached is shown.
				sonuc, hata = belgeModulu.ac(yol, atla, lambda m: wx.CallAfter(self._acilisAdimi, m)), None
			except Exception as h:
				log.error("NetOkur Dosya Okur: belge açılamadı: %s" % yol, exc_info=True)
				sonuc, hata = None, str(h) or h.__class__.__name__
			wx.CallAfter(self._acildi, sonuc, hata)

		threading.Thread(target=ac, name="NetOkur belge açma", daemon=True).start()

	def _acilisAdimi(self, metin):
		if self and self.belge is None and self.belgeler is None:
			self._bilgiGoster(metin)

	def _acildi(self, b, hata):
		if not self:
			return
		if hata:
			self._bilgiGoster("Belge açılamadı: " + hata)
			_hata(self, "Belge açılamadı: " + hata)
			return
		self.belge = b
		self._bilgiGoster(self._ozet(b), duyur=True)
		self.baslatD.Enable()
		self.etkinlik()
		self._surdurmeyiSor()

	def panodanAl(self):
		if self.calisiyor:
			return
		try:
			metin = api.getClipData()
		except Exception:
			metin = None
		if not metin or not metin.strip():
			_hata(self, "Panoda metin yok. Okutmak istediğiniz metni seçip Ctrl+C ile kopyalayın, sonra yeniden deneyin.")
			return
		import datetime

		self.belgeler = None
		self.belge = belgeModulu.metinden(metin, "Panodaki metin " + datetime.datetime.now().strftime("%Y-%m-%d %H.%M"))
		self.dosya.SetValue("Panodaki metin")
		if not self.klasorSecildi:
			self.klasor.ChangeValue(belgelerKlasoru())
		self.dosyaAdi.SetValue(self.belge.ad)
		self.baslatD.Enable()
		self.etkinlik()
		self._bilgiGoster(self._ozet(self.belge), duyur=True)

	@staticmethod
	def _ozet(b):
		karakter = b.karakterSayisi
		if karakter == 0:
			return "Belge açıldı ama içinde okunacak metin bulunamadı."
		metin = "Belge açıldı. "
		if b.bolumlu:
			metin += "%d %s, " % (len(b.sayfalar), b.bolumAdi)
		sayi = "{:,}".format(karakter).replace(",", ".")
		metin += "%s karakter. Normal hızda yaklaşık %s sürer." % (sayi, okumaModulu.sureMetni(karakter / 14.0))
		if b.taninan:
			metin += " %s metni taranmış resimden tanındı; tanıma hataları olabilir." % (
				"Bütün sayfaların" if b.taninan == len(b.sayfalar) else "%d sayfanın" % b.taninan
			)
		if b.ocrYok:
			metin += " %d taranmış sayfa okunamadı: Windows'ta Türkçe metin tanıma yüklü değil." % len(b.taranmis)
		return metin

	def _bilgiGoster(self, metin, duyur=False):
		self.belgeBilgisi.SetLabel(metin)
		self.Layout()
		if duyur:
			ui.message(metin)

	def _surdurmeyiSor(self):
		"""The document's reading into MP3 stopped before the end: it may go on from there."""
		ozet = okumaModulu.yarimOzeti(self.belge.yol) if self.belge.yol else None
		if not ozet or self.calisiyor:
			return
		if not _sor(
			self,
			"Bu belgenin MP3 dosyasına okunması yarım kalmış (%s).\n\n"
			"Kaldığı yerden, o zamanki ayarlarla sürdürülsün mü? Hayır derseniz yarım kalan kısım silinir." % ozet,
		):
			okumaModulu.yarimKalaniSil(self.belge.yol)
			return
		o = okumaModulu.surdurulecek(self.belge, self.sesler)
		if o is None:
			return
		self._ayarlariGoster(o)
		self._calistir(o)

	def _ayarlariGoster(self, o):
		"""The settings of a reading that goes on, so the window shows what is used."""
		kodlar = list(self.sesler)
		if o.ses.kod in kodlar:
			self.ses.SetSelection(kodlar.index(o.ses.kod))
		for ad in ("hiz", "ekHiz", "duzey", "perde", "tiz", "bas", "yanki", "cumleArasi", "paragrafArasi"):
			getattr(self, ad).SetValue(getattr(o, ad))
		self.hazir.eslestir()
		if o.kalite in okumaModulu.KALITELER:
			self.kalite.SetSelection(okumaModulu.KALITELER.index(o.kalite))
		self.bolme.SetSelection([b[0] for b in BOLMELER].index(o.bolme))
		self.dakika.SetValue(o.bolmeDakika)
		self.sayfa.SetValue(o.bolmeSayfa)
		self.yer.SetSelection([x[0] for x in YERLER].index(o.yer))
		self.klasor.ChangeValue(o.klasor)
		self.dosyaAdi.SetValue(o.dosyaAdi)
		self.etiket.SetValue(o.etiketle)

	def _klasorDegisti(self, olay):
		olay.Skip()
		# A box left empty means the documents' own folders again.
		self.klasorSecildi = bool(self.klasor.GetValue().strip())

	def _baslikAtlaDegisti(self):
		"""Kept at once, as in the program: it decides how a PDF is opened. An open PDF is read again."""
		a = ayarlar.Ayarlar()
		a.dosyaOkurKoy("baslikAtla", self.baslikAtla.GetValue())
		try:
			a.kaydet()
		except OSError:
			log.error("NetOkur: Dosya Okur ayarı kaydedilemedi", exc_info=True)
		if self.belge is not None and self.belge.yol and not self.calisiyor and self.belge.yol.lower().endswith(".pdf"):
			self.ac(self.belge.yol)

	def klasorSec(self):
		with wx.DirDialog(self, "MP3 dosyalarının kaydedileceği klasörü seçin", defaultPath=self.klasor.GetValue()) as d:
			if d.ShowModal() == wx.ID_OK:
				self.klasor.SetValue(d.GetPath())

	# --- the reading ---

	def dinlemeAyari(self):
		"""The voice and settings chosen here, which Dinle reads with; None without a voice."""
		ses = self._seciliSes()
		return self._hazirla(None, ses, "", "") if ses is not None else None

	def _seciliSes(self):
		i = self.ses.GetSelection()
		return list(self.sesler.values())[i] if 0 <= i < len(self.sesler) else None

	def _hazirla(self, b, ses, klasor, ad):
		o = okumaModulu.Okuma()
		o.belge, o.ses, o.klasor, o.dosyaAdi = b, ses, klasor, ad
		for alan in ("hiz", "ekHiz", "duzey", "perde", "tiz", "bas", "yanki", "cumleArasi", "paragrafArasi"):
			setattr(o, alan, getattr(self, alan).GetValue())
		o.kalite = okumaModulu.KALITELER[max(0, self.kalite.GetSelection())]
		o.bolme = BOLMELER[self.bolme.GetSelection()][0]
		o.bolmeDakika = self.dakika.GetValue()
		o.bolmeSayfa = self.sayfa.GetValue()
		o.yer = YERLER[max(0, self.yer.GetSelection())][0]
		o.etiketle = self.etiket.GetValue()
		return o

	def baslat(self):
		ses = self._seciliSes()
		if ses is None or self.calisiyor:
			return
		if self.belgeler:
			self.topluBaslat(ses)
			return
		if self.belge is None:
			return
		ad = okumaModulu._gecerliAd(self.dosyaAdi.GetValue())
		klasor = self.klasor.GetValue().strip() or (os.path.dirname(self.belge.yol) if self.belge.yol else belgelerKlasoru())
		if not ad:
			_hata(self, "MP3 dosya adını yazın.")
			return
		if self.belge.karakterSayisi == 0:
			_hata(self, "Bu belgede okunacak metin yok.")
			return
		o = self._hazirla(self.belge, ses, klasor, ad)
		var = [f for f in o.olasiDosyalar() if os.path.isfile(f)]
		if var and not _sor(self, "%s zaten var. Üzerine yazılsın mı?" % os.path.basename(var[0])):
			return
		self._calistir(o)

	def topluBaslat(self, ses):
		"""Several documents, one after another, each under its own name."""
		# Empty: each document into its own folder.
		klasor = self.klasor.GetValue().strip() if self.klasorSecildi else ""
		yarim = [y for y in self.belgeler if okumaModulu.yarimKaldi(y)]
		surdur = False
		if yarim:
			surdur = _sor(
				self,
				"Seçtiğiniz belgelerden %d tanesinin MP3 dosyasına okunması yarım kalmış: %s.\n\n"
				"Bunlar kaldıkları yerden, o zamanki ayarlarla sürdürülsün mü? Hayır derseniz baştan okunurlar."
				% (len(yarim), ", ".join(os.path.basename(y) for y in yarim)),
			)
			if not surdur:
				for y in yarim:
					okumaModulu.yarimKalaniSil(y)
		bos = belgeModulu.Belge()
		var = []
		for y in self.belgeler:
			if surdur and y in yarim:
				continue
			o = self._hazirla(bos, ses, klasor or os.path.dirname(y), okumaModulu._gecerliAd(os.path.splitext(os.path.basename(y))[0]))
			var += [f for f in o.olasiDosyalar() if os.path.isfile(f)]
		if var and not _sor(
			self,
			"Aynı adda %d MP3 dosyası zaten var (%s%s). Üzerlerine yazılsın mı?"
			% (len(var), ", ".join(os.path.basename(f) for f in var[:5]), "..." if len(var) > 5 else ""),
		):
			return
		# The settings are taken now; the queue's thread does not touch the window.
		kuyruk = okumaModulu.Kuyruk(
			self.belgeler, self._hazirla(None, ses, klasor, ""), self.sesler, surdur, self.baslikAtla.GetValue()
		)
		self._calistir(kuyruk, "%d belgenin okunması başladı." % len(self.belgeler) if len(self.belgeler) > 1 else "Okuma başladı.")

	def _calistir(self, o, metin=None):
		self.okuma = o
		o.ilerleme = lambda yuzde, metin: wx.CallAfter(self._ilerlemeGoster, yuzde, metin)
		if isinstance(o, okumaModulu.Kuyruk):
			o.bitti = lambda dosyalar, hatalar, iptal: wx.CallAfter(self._topluBitti, dosyalar, hatalar, iptal)
		else:
			o.bitti = lambda dosyalar, hata, iptal: wx.CallAfter(self._bitti, dosyalar, hata, iptal)
		self._sonDuyuru = -1
		self.ilerleme.SetValue(0)
		if metin is None:
			metin = "Okuma kaldığı yerden sürüyor." if o.surduruluyor else "Okuma başladı."
		self.durum.SetLabel(metin)
		self.baslatD.Disable()
		self.iptalD.Enable()
		self.iptalD.SetFocus()
		o.baslat()
		self.etkinlik()
		ui.message(metin)

	def iptalEt(self):
		if self.okuma is not None:
			self.okuma.iptalEt()

	def _ilerlemeGoster(self, yuzde, metin):
		if not self:
			return
		self.ilerleme.SetValue(max(0, min(100, yuzde)))
		self.durum.SetLabel(metin)
		self.Layout()
		# Spoken every ten percent while the window is in front.
		if yuzde // 10 != self._sonDuyuru:
			self._sonDuyuru = yuzde // 10
			if yuzde > 0 and self.IsShown() and self.IsActive():
				ui.message(metin)

	def _bitti(self, dosyalar, hata, iptal):
		if not self:
			return
		self.baslatD.Enable(self.belge is not None or bool(self.belgeler))
		self.iptalD.Disable()
		self.etkinlik()
		tamam = " Tamamlanan %d dosya klasörde duruyor." % len(dosyalar) if dosyalar else ""
		if hata:
			metin = "Okuma bir hata nedeniyle durdu: " + hata
			self.durum.SetLabel(metin)
			# Left alone overnight, the computer is still put to sleep or shut down.
			if self._bitinceUygula(metin):
				return
			self._haberVer(metin + tamam, hata=True)
			return
		if iptal:
			metin = "Okuma iptal edildi." + tamam + " Belgeyi yeniden açtığınızda kaldığı yerden sürdürebilirsiniz."
			self.durum.SetLabel(metin)
			self._haberVer(metin)
			return
		self.ilerleme.SetValue(100)
		metin = "Okuma tamamlandı. " + (
			"%s oluşturuldu." % os.path.basename(dosyalar[0]) if len(dosyalar) == 1 else "%d MP3 dosyası oluşturuldu." % len(dosyalar)
		)
		self.durum.SetLabel(metin)
		if not self._bitinceUygula(metin):
			self._haberVer(metin)

	def _topluBitti(self, dosyalar, hatalar, iptal):
		if not self:
			return
		self.baslatD.Enable(bool(self.belgeler) or self.belge is not None)
		self.iptalD.Disable()
		self.etkinlik()
		if iptal:
			metin = (
				"Okuma iptal edildi. %d MP3 dosyası tamamlandı. "
				"Belgeleri yeniden seçtiğinizde yarım kalan kaldığı yerden sürdürülebilir." % len(dosyalar)
			)
		else:
			self.ilerleme.SetValue(100)
			metin = "Okuma tamamlandı. %d MP3 dosyası oluşturuldu." % len(dosyalar)
		if not iptal and self._bitinceUygula(metin):
			self.durum.SetLabel(metin)
			return
		if hatalar:
			self.durum.SetLabel(metin + " %d belge okunamadı." % len(hatalar))
			self._haberVer(metin + "\n\nOkunamayan belgeler:\n" + "\n".join(hatalar), hata=True)
		else:
			self.durum.SetLabel(metin)
			self._haberVer(metin)

	def _bitinceUygula(self, neden):
		"""The sleep or shut down chosen for a reading that ended (not one that was cancelled).
		True when it went ahead."""
		islem = BITINCE[max(0, self.bitince.GetSelection())][0]
		self.bitince.SetSelection(0)
		if islem == "yok":
			return False
		ust = self if self.IsShown() else gui.mainFrame
		gui.mainFrame.prePopup()
		try:
			with GeriSayim(ust, islem, neden) as d:
				if d.ShowModal() != wx.ID_OK:
					return False
		finally:
			gui.mainFrame.postPopup()
		try:
			gucIslemi(islem)
			return True
		except Exception as h:
			log.error("NetOkur: güç işlemi yapılamadı", exc_info=True)
			_hata(ust, "Bilgisayar %s: %s" % ("uyku moduna alınamadı" if islem == "uyku" else "kapatılamadı", h))
			return False

	def _haberVer(self, metin, hata=False):
		self.Layout()
		if self.IsShown():
			self.baslatD.SetFocus()
			(_hata if hata else _bilgi)(self, metin)
		else:
			# The window was closed meanwhile: said without taking the focus away.
			ui.message("NetOkur Dosya Okur: " + metin)

	def dinle(self):
		ses = self._seciliSes()
		if ses is None:
			return
		ornek = next((p for s in self.belge.sayfalar for p in s), None) if self.belge else None
		ornek = (ornek or "Bu ses, seçtiğiniz hız ve perdeyle belgenizi okuyacak.")[:300]
		o = self._hazirla(self.belge, ses, "", "")
		if self._oynatici is not None:
			self._oynatici.stop()

		def calis():
			try:
				pcm, hz = o.ornek(ornek)
				oynatici = nvwave.WavePlayer(channels=1, samplesPerSec=hz, bitsPerSample=16, outputDevice=config.conf["audio"]["outputDevice"])
				self._oynatici = oynatici
				oynatici.feed(pcm)
				oynatici.idle()
				oynatici.close()
			except Exception:
				log.error("NetOkur Dosya Okur: örnek okunamadı", exc_info=True)
			finally:
				self._oynatici = None

		threading.Thread(target=calis, name="NetOkur Dosya Okur dinle", daemon=True).start()

	def varsayilanYap(self):
		a = ayarlar.Ayarlar()
		ses = self._seciliSes()
		if ses is not None:
			a.dosyaOkurKoy("ses", ses.kod)
		for alan in ("hiz", "ekHiz", "duzey", "perde", "tiz", "bas", "yanki", "cumleArasi", "paragrafArasi"):
			a.dosyaOkurKoy(alan, getattr(self, alan).GetValue())
		a.dosyaOkurKoy("kalite", okumaModulu.KALITELER[max(0, self.kalite.GetSelection())])
		a.dosyaOkurKoy("etiketle", self.etiket.GetValue())
		# A folder the user chose is kept; otherwise each document's own folder stays the default.
		a.dosyaOkurKoy("klasor", self.klasor.GetValue().strip() if self.klasorSecildi else "")
		try:
			a.kaydet()
		except OSError:
			log.error("NetOkur: Dosya Okur ayarları kaydedilemedi", exc_info=True)
			_hata(self, "Ayarlar kaydedilemedi.")
			return
		_bilgi(self, "Ses, hız, ek hız, ses düzeyi, perde, tiz, bas, yankı, duraklamalar, kalite, kayıt klasörü ve etiket seçimi varsayılan olarak kaydedildi.")

	def kapat(self):
		"""NVDA is closing: a reading in progress stops; its place is saved, so it can go on later."""
		if self.okuma is not None and self.okuma.calisiyor:
			self.okuma.iptalEt()
			self.okuma._thread.join(10)
		self.Destroy()
