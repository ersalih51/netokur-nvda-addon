# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: on an update NVDA puts the new version in a new folder and removes
# the old one, so the user's data (veri: settings, dictionary, changed rule lists) is
# copied over from the version installed now. The engine and the voices are in NetOkur in
# NVDA's settings folder (synthDrivers\netokur\ayarlar.py); they go when the add-on is
# removed, and stay on an update.

import os
import shutil

import addonHandler
import globalVars


def onInstall():
	yeni = addonHandler.getCodeAddon()
	eski = yeni.installPath
	kaynak = os.path.join(eski, "veri")
	hedef = os.path.join(yeni.path, "veri")
	if os.path.normcase(os.path.abspath(kaynak)) == os.path.normcase(os.path.abspath(hedef)) or not os.path.isdir(kaynak):
		return
	shutil.copytree(kaynak, hedef, dirs_exist_ok=True)


def onUninstall():
	# The voice manager's downloads (sesYoneticisi.GECICI), if NVDA was closed during one.
	import tempfile

	shutil.rmtree(os.path.join(tempfile.gettempdir(), "NetOkur-NVDA"), ignore_errors=True)
	# NVDA runs this for the old version on an update too; the new one is then waiting next to
	# it (addonHandler.ADDON_PENDINGINSTALL_SUFFIX) and the engine and the voices stay.
	if os.path.isdir(os.path.dirname(os.path.abspath(__file__)) + ".pendingInstall"):
		return
	shutil.rmtree(os.path.join(globalVars.appArgs.configPath, "NetOkur"), ignore_errors=True)
