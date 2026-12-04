# NetOkur: Lisans ve Sestek İzni / License and Sestek Permission

## Türkçe

### 1. Eklentinin kendi kodu

NetOkur eklentisinin bütün Python kodu GNU Genel Kamu Lisansı sürüm 2 ya da daha yeni bir sürümüyle (GPL v2 ya da sonrası) lisanslanmıştır. Lisans metni bu klasördeki `COPYING.txt` dosyasındadır. Bu kapsamda şunlar vardır: ses sürücüsü, NetOkur menüsü, ses yöneticisi, ayarlar, Dosya Okur, Dinle, sözlük, yardım ve hakkında bölümleri. Kaynak kodu: https://github.com/ersalih51/netokur-nvda-addon

### 2. NetOkur motoru ve sesleri

NetOkur ses motoru ile NetOkur Gül, Gül HD Premium, Sinan, Levent ve Ersin sesleri, Sestek Ses ve İletişim Bilgisayar Teknolojileri A.Ş.'ye aittir (https://www.sestek.com). NetOkur'un eski sürümlerinin GVZ ve GVZ Plus sesleri de Sestek'e aittir. Bu sesleri konuşturan GVZ motoru (GvzMotor.dll) NetOkur projesinin kendi motorudur.

Bunlar GPL kapsamında değildir ve eklenti paketinin içinde yer almaz. Kullanıcı isterse, eklentideki ses yöneticisi bunları GitHub'dan ayrı olarak indirir. NetOkur motoru ilk sesle birlikte iner.

Bu düzen NVDA'nın kendi lisansına uygundur. NVDA'nın lisansındaki "Non-GPL Components in Plugins and Drivers" istisnası, bir ses sürücüsünün kapalı lisanslı bir sentezleyici kullanabileceğini açıkça söyler.

### 3. Sestek'in yazılı izni

- **30 Ekim 2026:** Sestek ekibiyle telefonda görüşüldü. Sestek'in NetOkur'a artık destek vermediği, kendi geliştirmemizde ise bir sakınca olmadığı iletildi.
- **19 Kasım 2026:** Salih Eroğul Sestek'e yazdı ve yazılı izin istedi. Sorduğu konular şunlardı:
  - motor ve ses dosyalarını değiştirmek ve geliştirmek,
  - bu dosyaları içeren eklentileri görme engelli kullanıcılarla ücretsiz paylaşmak,
  - aynı sesleri Android ve iOS uygulamalarında kullanmak.
- **24 Kasım 2026:** Sestek yönetimi adına Sedat Polat (Senior IT Specialist) yazılı izin verdi. İzin, NetOkur motorunun ve seslerinin görme engellilere yönelik ücretsiz mobil uygulamada kullanılmasını kapsıyor.
- **Aynı gün, 24 Kasım 2026:** İznin Windows'ta NVDA ekran okuyucusu için hazırlanan ücretsiz eklentileri de kapsayıp kapsamadığı soruldu. Sedat Polat'ın yanıtı: "Aynı koşullar doğrultusunda evet."

İznin koşulları:

1. Uygulama görme engelli kullanıcılara ücretsiz sunulacak ve ticari amaçla kullanılmayacak.
2. Sestek herhangi bir kaynak kod paylaşmayacak.
3. Sestek geliştirme, yayın ve bakım sürecinde teknik destek ya da ek bir çalışma sağlamayacak.
4. NetOkur ve sesler yalnızca bu çalışma kapsamında kullanılacak. Bu çalışma, Salih Eroğul'un NetOkur projesidir: NVDA eklentileri, Windows programı ve mobil uygulamalar.

### 4. Kişisel verilerin korunması

Yazışmada telefon numaraları ve e-posta adresleri vardır. Bu yüzden e-postaların aslı herkese açık olarak yayınlanmamıştır. Bu, 6698 sayılı Kişisel Verilerin Korunması Kanunu'na ve e-postadaki gizlilik notuna uygun davranmak içindir. NV Access isterse yazışmanın aslı addon-reviews@nvaccess.org adresine doğrudan gönderilir.

### 5. PDFium

PDF dosyalarını okuyan PDFium (Google) eklentiyle gelir. Lisansı ve kullandığı kitaplıkların lisansları eklentinin `pdf` klasöründedir.

## English

### 1. Add-on source code

All Python code of the NetOkur add-on is licensed under the GNU General Public License version 2 or later (GPL v2 or later). The license text is in `COPYING.txt` in this folder. This covers the speech synthesizer driver, the NetOkur menu, the voice manager, the settings, Dosya Okur, Dinle, the dictionary, and the help and about sections. Source code: https://github.com/ersalih51/netokur-nvda-addon

### 2. NetOkur engine and voices

The NetOkur speech engine and the NetOkur Gül, Gül HD Premium, Sinan, Levent and Ersin voices are the property of Sestek Ses ve İletişim Bilgisayar Teknolojileri A.Ş. (https://www.sestek.com). The GVZ and GVZ Plus voices of earlier NetOkur versions are also Sestek's property. The GVZ engine that speaks them (GvzMotor.dll) is the NetOkur project's own engine.

These are not covered by the GPL and are not included in the add-on package. If the user chooses to, the add-on's voice manager downloads them separately from GitHub. The NetOkur engine is downloaded with the first voice.

This follows NVDA's own license. Its "Non-GPL Components in Plugins and Drivers" exception states that a speech synthesizer driver may use a speech synthesizer under a proprietary license.

### 3. Written permission from Sestek

- **30 October 2026:** In a phone call, the Sestek team said that Sestek no longer supports NetOkur and has no objection to independent development.
- **19 November 2026:** Salih Eroğul wrote to Sestek asking for written permission to:
  - modify and develop the engine and voice files,
  - share add-ons containing these files with blind users free of charge,
  - use the same voices in Android and iOS apps.
- **24 November 2026:** On behalf of Sestek management, Sedat Polat (Senior IT Specialist) granted written permission. The permission covers using the NetOkur engine and voices in a free mobile application for blind users.
- **Same day, 24 November 2026:** Asked whether the permission also covers free NVDA add-ons for Windows, Sedat Polat replied: "Yes, under the same conditions."

Conditions of the permission:

1. The application is offered free of charge to blind users and is not used for commercial purposes.
2. Sestek shares no source code.
3. Sestek provides no technical support or additional work for development, publishing or maintenance.
4. NetOkur and the voices are used only within the scope of this work. This work is Salih Eroğul's NetOkur project: NVDA add-ons, the Windows program and mobile apps.

### 4. Privacy

The correspondence contains phone numbers and e-mail addresses. For this reason, the original e-mails are not published. This follows the Turkish Personal Data Protection Law No. 6698 and the confidentiality notice in the e-mails. If NV Access asks, the original correspondence will be sent directly to addon-reviews@nvaccess.org.

### 5. PDFium

PDFium (Google), which reads PDF files, comes with the add-on. Its license and the licenses of the libraries it uses are in the add-on's `pdf` folder.
