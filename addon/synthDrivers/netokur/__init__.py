# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the synthesizer "NetOkur".
#
# The engines and the NetOkur layer (netokur.dll) run inside NVDA, from the engine package
# the voice manager installs (ayarlar); the voices it installs are chosen in the Voice box
# of NVDA's speech settings. One thread speaks: netokur.dll makes
# a whole utterance at once (a few hundredths of a second) and hands back its audio
# with NVDA's indexes between the right bytes; the audio goes to NVDA's own player.

import ctypes
import queue
import threading
from collections import OrderedDict

import config
import globalVars
import nvwave
from logHandler import log
from speech.commands import (
	BreakCommand,
	CharacterModeCommand,
	IndexCommand,
	LangChangeCommand,
	PitchCommand,
)
from synthDriverHandler import SynthDriver as _SynthDriver, VoiceInfo, synthDoneSpeaking, synthIndexReached

from . import ayarlar
from .katman import NkGeri, NkParca, _katmaniYukle, _Ses, olc  # noqa: F401 (olc: the settings window)


class SynthDriver(_SynthDriver):
	name = "netokur"
	description = "NetOkur"
	supportedSettings = (
		_SynthDriver.VoiceSetting(),
		_SynthDriver.RateSetting(),
		_SynthDriver.PitchSetting(),
		_SynthDriver.VolumeSetting(),
	)
	supportedCommands = {IndexCommand, PitchCommand, CharacterModeCommand, BreakCommand, LangChangeCommand}
	supportedNotifications = {synthIndexReached, synthDoneSpeaking}

	@classmethod
	def check(cls):
		# Listed once the engine package and at least one voice are installed.
		try:
			return bool(ayarlar.sesleriBul())
		except Exception:
			log.error("NetOkur: denetim başarısız", exc_info=True)
			return False

	def __init__(self):
		super().__init__()
		self._sesler = ayarlar.sesleriBul()
		if not self._sesler:
			raise RuntimeError("NetOkur: kurulu ses yok")
		k = _katmaniYukle()
		k.nk_sozluk(ayarlar.SOZLUK)
		# On the sign-in and other secure screens only: the layer then removes the logging key
		# the engine writes to the registry there (it cannot anywhere else).
		k.nk_guvenli_ekran(1 if globalVars.appArgs.secure else 0)
		self._ayarlar = ayarlar.Ayarlar()
		self._gecikmeyiBagla()
		self._acik = {}  # code -> _Ses
		self._kapanacak = []  # voices replaced while one may be speaking; closed by the speaking thread
		self._kod = next(iter(self._sesler))
		self._rate = 50
		self._pitch = 50
		self._volume = 100
		self._player = None
		self._player_bicim = None
		self._kuyruk = queue.Queue()
		self._iptal = threading.Event()
		self._konusan = None  # the _Ses speaking now, for stopping it
		self._kilit = threading.Lock()
		self._geri = NkGeri(self._geriCagri)
		self._toplanan = bytearray()
		self._dongu = threading.Thread(target=self._calis, name="NetOkur", daemon=True)
		self._dongu.start()
		self._sesiAc(self._kod)

	# --- Voices ---

	def _getAvailableVoices(self):
		return OrderedDict((kod, VoiceInfo(kod, s.ad, "tr")) for kod, s in self._sesler.items())

	def _get_voice(self):
		return self._kod

	def _set_voice(self, kod):
		if kod not in self._sesler:
			return
		self._kod = kod
		self._sesiAc(kod)

	def _sesiAc(self, kod):
		with self._kilit:
			ses = self._acik.get(kod)
			if ses is None:
				ses = _Ses(self._sesler[kod], self._ayarlar)
				self._acik[kod] = ses
			ses.ayarla(self._ayarlar)
			self._oynaticiHazirla(ses)

	def _oynaticiHazirla(self, ses):
		# Under self._kilit. The player follows the audio format of the voice about to speak.
		if self._player is None or self._player_bicim != (ses.kanal, ses.hz, ses.bit):
			if self._player:
				self._player.close()
			self._player = nvwave.WavePlayer(
				channels=ses.kanal,
				samplesPerSec=ses.hz,
				bitsPerSample=ses.bit,
				outputDevice=config.conf["audio"]["outputDevice"],
			)
			self._player_bicim = (ses.kanal, ses.hz, ses.bit)

	def dinlet(self, kod, metin):
		"""The Dinle buttons of the NetOkur settings: the text in the given voice, which need
		not be the one chosen in NVDA."""
		if kod not in self._sesler or not metin.strip():
			return
		self.cancel()
		with self._kilit:
			if kod not in self._acik:
				ses = _Ses(self._sesler[kod], self._ayarlar)
				ses.ayarla(self._ayarlar)
				self._acik[kod] = ses
		self._iptal.clear()
		self._kuyruk.put(([("parcalar", [(metin, self._perde(self._pitch), 0, -1)])], kod, (self._rate - 50) // 5, self._volume))

	def ayarlariYenile(self, yeni=None):
		"""Give every open voice the given settings (tried in the settings panel, not saved),
		or, without them, the saved ones read again."""
		self._ayarlar = yeni if yeni is not None else ayarlar.Ayarlar()
		with self._kilit:
			for kod, ses in list(self._acik.items()):
				if ses.degerler is not None and ses.degerler != ayarlar.gvzDegerleri(ses.bilgi, self._ayarlar):
					# A GVZ voice's engine values changed (speed handling, NetOkur rule lists): it is
					# opened again; the old one is closed once it is surely not speaking.
					try:
						yeni_ = _Ses(ses.bilgi, self._ayarlar)
					except Exception:
						log.error("NetOkur: %s yeniden açılamadı", ses.bilgi.ad, exc_info=True)
					else:
						self._acik[kod] = yeni_
						self._kapanacak.append(ses)
						ses = yeni_
				ses.ayarla(self._ayarlar)
		if self._kapanacak:
			self.cancel()
			self._kuyruk.put(([], None, 0, 0))  # wakes the speaking thread to close them

	# --- NVDA's delayed character descriptions ---

	def _gecikmeyiBagla(self):
		# With its "delayed character descriptions" option on, NVDA says a character, waits a
		# fixed second and then says its description ("a ... Adana"). While NetOkur is the
		# synthesizer the wait is the one set in the Konuşma tab, and with 0 only the description
		# is said ("Adana"). NVDA's own functions come back when the driver is closed.
		self._kancalar = []  # (name, NVDA's function, ours)
		self._bagli = False
		try:
			import inspect
			import textInfos
			import speech.speech as konusma
			from controlTypes import OutputReason
		except ImportError:
			return
		adlar = ("getSingleCharDescriptionDelayMS", "_getTextInfoSpeech_considerSpelling", "getSpellingSpeech", "getSingleCharDescription")
		if not all(callable(getattr(konusma, ad, None)) for ad in adlar):
			log.warning("NetOkur: karakter açıklaması gecikmesi bu NVDA sürümünde bulunamadı")
			return
		ozgunGecikme, ozgunHarf, ozgunYazim, ozgunAciklama = (getattr(konusma, ad) for ad in adlar)
		imza = inspect.signature(ozgunHarf)

		def gecikme():
			if not self._bagli:
				return ozgunGecikme()
			return self._ayarlar.genel("karakterGecikmesi")

		def yalnizAciklama(a, k):
			# A character reached by moving the caret, with the delayed descriptions on and a wait of 0.
			if not self._bagli or self._ayarlar.genel("karakterGecikmesi") != 0:
				return False
			try:
				d = imza.bind(*a, **k).arguments
			except TypeError:
				return False
			return d.get("unit") == textInfos.UNIT_CHARACTER and d.get("reason") == OutputReason.CARET and config.conf["speech"]["delayedCharacterDescriptions"]

		def aciklamali(text, *a, **k):
			# The character spelt with its description ("Adana"), or itself when it has none.
			a = list(a)
			if len(a) >= 2:
				a[1] = True
			else:
				k["useCharacterDescriptions"] = True
			return ozgunYazim(text, *a, **k)

		def aciklamasiz(*a, **k):
			return iter(())

		def harf(*a, **k):
			if not yalnizAciklama(a, k):
				return (yield from ozgunHarf(*a, **k))
			# NVDA's own sequence, made with the description in place of the character and no
			# delayed description after it. It is made at once, so the swap lasts only for it.
			g = ozgunHarf(*a, **k)
			konusma.getSpellingSpeech, konusma.getSingleCharDescription = aciklamali, aciklamasiz
			try:
				parcalar = []
				while True:
					try:
						parcalar.append(next(g))
					except StopIteration as son:
						sonuc = son.value
						break
			finally:
				konusma.getSpellingSpeech, konusma.getSingleCharDescription = ozgunYazim, ozgunAciklama
			yield from parcalar
			return sonuc

		self._konusma = konusma
		self._kancalar = [("getSingleCharDescriptionDelayMS", ozgunGecikme, gecikme), ("_getTextInfoSpeech_considerSpelling", ozgunHarf, harf)]
		for ad, _, bizim in self._kancalar:
			setattr(konusma, ad, bizim)
		self._bagli = True

	def _gecikmeyiCoz(self):
		self._bagli = False
		# Only where nothing else has put its own in since; ours then simply hands on to NVDA's.
		for ad, ozgun, bizim in self._kancalar:
			if getattr(self._konusma, ad) is bizim:
				setattr(self._konusma, ad, ozgun)
		self._kancalar = []

	# --- Rate, pitch, volume: NVDA's 0..100 ---

	def _get_rate(self):
		return self._rate

	def _set_rate(self, deger):
		self._rate = int(deger)

	def _get_pitch(self):
		return self._pitch

	def _set_pitch(self, deger):
		self._pitch = int(deger)

	def _get_volume(self):
		return self._volume

	def _set_volume(self, deger):
		self._volume = int(deger)

	# --- Speaking ---

	@staticmethod
	def _perde(deger):
		# As NVDA's SAPI driver sends it: -25..25, 0 the voice's own pitch.
		return max(-25, min(25, (int(deger) - 50) // 2))

	def speak(self, speechSequence):
		parcalar = []  # pieces up to a break; a break ends them
		istek = []
		perde = self._perde(self._pitch)
		hecele = 0
		for oge in speechSequence:
			if isinstance(oge, str):
				if oge:
					parcalar.append((oge, perde, hecele, -1))
			elif isinstance(oge, IndexCommand):
				parcalar.append((None, perde, 0, oge.index))
			elif isinstance(oge, PitchCommand):
				perde = self._perde(getattr(oge, "newValue", self._pitch))
			elif isinstance(oge, CharacterModeCommand):
				hecele = 1 if oge.state else 0
			elif isinstance(oge, BreakCommand):
				istek.append(("parcalar", parcalar))
				istek.append(("sessizlik", oge.time))
				parcalar = []
			# LangChangeCommand: NetOkur voices speak Turkish only.
		istek.append(("parcalar", parcalar))
		self._iptal.clear()
		self._kuyruk.put((istek, self._kod, (self._rate - 50) // 5, self._volume))

	def cancel(self):
		self._iptal.set()
		try:
			while True:
				self._kuyruk.get_nowait()
		except queue.Empty:
			pass
		konusan = self._konusan
		if konusan and konusan.tutamac:
			_katmaniYukle().nk_durdur(konusan.tutamac)
		if self._player:
			self._player.stop()

	def pause(self, switch):
		if self._player:
			self._player.pause(switch)

	def _geriCagri(self, tur, veri, boy, baglam):
		# Called by netokur.dll on the speaking thread, while it hands an utterance over.
		if self._iptal.is_set():
			return
		if tur == 0:
			if boy > 0:
				self._toplanan += ctypes.string_at(veri, boy)
			return
		# An index: the audio before it is fed with the index as its end.
		self._besle(lambda index=boy: synthIndexReached.notify(synth=self, index=index))

	def _besle(self, onDone=None):
		veri = bytes(self._toplanan) if self._toplanan else b"\0\0"
		self._toplanan = bytearray()
		try:
			self._player.feed(veri, onDone=onDone)
		except Exception:
			log.error("NetOkur: ses çalınamadı", exc_info=True)

	def _calis(self):
		while True:
			is_ = self._kuyruk.get()
			if is_ is None:
				return
			istek, kod, hiz, duzey = is_
			try:
				self._konus(istek, kod, hiz, duzey)
			except Exception:
				log.error("NetOkur: konuşma başarısız", exc_info=True)
			self._konusan = None
			with self._kilit:
				eskiler, self._kapanacak = self._kapanacak, []
			for ses in eskiler:
				ses.kapat()
			if self._kuyruk.empty() and not self._iptal.is_set():
				try:
					self._player.idle()
				except Exception:
					log.error("NetOkur: ses bitirilemedi", exc_info=True)
				synthDoneSpeaking.notify(synth=self)

	def _konus(self, istek, kod, hiz, duzey):
		with self._kilit:
			ses = self._acik.get(kod)
			if ses is None:
				return
			self._oynaticiHazirla(ses)
		self._konusan = ses
		k = _katmaniYukle()
		for tur, deger in istek:
			if self._iptal.is_set():
				return
			if tur == "sessizlik":
				adet = int(ses.hz * ses.kanal * max(0, deger) / 1000)
				self._toplanan += b"\0" * (adet * (ses.bit // 8))
				continue
			if not deger:
				continue
			dizi = (NkParca * len(deger))(*(NkParca(m, p, h, i) for m, p, h, i in deger))
			# Audio still gathered here (the silence of a break) goes out before the next index.
			k.nk_konus(ses.tutamac, dizi, len(deger), hiz, duzey, self._geri, None)
			if self._iptal.is_set():
				self._toplanan = bytearray()
				return
			if self._toplanan:
				self._besle()

	def terminate(self):
		self.cancel()
		self._kuyruk.put(None)
		self._dongu.join(2)
		with self._kilit:
			for ses in list(self._acik.values()) + self._kapanacak:
				ses.kapat()
			self._acik.clear()
			self._kapanacak = []
		if self._player:
			self._player.close()
			self._player = None
		self._gecikmeyiCoz()
		super().terminate()
