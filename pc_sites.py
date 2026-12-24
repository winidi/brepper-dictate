"""Well-known web sites by the names people say: "names; more names | address |
address of its search with %s for the words". The first name is the one told
to the person. Only data; pc_open.py looks names up here, so that "öffne
Kleinanzeigen" needs no address."""

SITES = """\
Google; google suche; google search|https://www.google.com|https://www.google.com/search?q=%s
YouTube; you tube|https://www.youtube.com|https://www.youtube.com/results?search_query=%s
YouTube Music|https://music.youtube.com|https://music.youtube.com/search?q=%s
Gmail; google mail; googlemail|https://mail.google.com|https://mail.google.com/mail/u/0/#search/%s
Google Maps; maps; google karten|https://www.google.com/maps|https://www.google.com/maps/search/%s
Google Drive; drive|https://drive.google.com|https://drive.google.com/drive/search?q=%s
Google Docs; google dokumente|https://docs.google.com/document|
Google Sheets; google tabellen|https://docs.google.com/spreadsheets|
Google Slides; google präsentationen|https://docs.google.com/presentation|
Google Kalender; google calendar|https://calendar.google.com|
Google Fotos; google photos|https://photos.google.com|https://photos.google.com/search/%s
Google Übersetzer; google translate; übersetzer|https://translate.google.com|https://translate.google.com/?sl=auto&text=%s
Google News|https://news.google.com|https://news.google.com/search?q=%s
Google Meet|https://meet.google.com|
Google Keep; google notizen|https://keep.google.com|
Google Bilder; google bildersuche; google images|https://images.google.com|https://www.google.com/search?udm=2&q=%s
Google Play; play store|https://play.google.com/store|https://play.google.com/store/search?q=%s
Google Scholar|https://scholar.google.com|https://scholar.google.com/scholar?q=%s
Gemini; google gemini|https://gemini.google.com|
Search Console; google search console|https://search.google.com/search-console|
Google Analytics|https://analytics.google.com|
Bing|https://www.bing.com|https://www.bing.com/search?q=%s
DuckDuckGo; duck duck go|https://duckduckgo.com|https://duckduckgo.com/?q=%s
Ecosia|https://www.ecosia.org|https://www.ecosia.org/search?q=%s
Startpage|https://www.startpage.com|https://www.startpage.com/sp/search?query=%s
Perplexity|https://www.perplexity.ai|https://www.perplexity.ai/search?q=%s
ChatGPT; chat gpt; chat g p t|https://chatgpt.com|https://chatgpt.com/?q=%s
Claude; claude ai|https://claude.ai|
Mistral; le chat|https://chat.mistral.ai|
DeepL; deep l|https://www.deepl.com/translator|https://www.deepl.com/translator#auto/de/%s
Copilot; microsoft copilot|https://copilot.microsoft.com|
Grok|https://grok.com|
Hugging Face|https://huggingface.co|https://huggingface.co/search/full-text?q=%s
Wikipedia; wiki|https://de.wikipedia.org|https://de.wikipedia.org/w/index.php?search=%s
Wiktionary|https://de.wiktionary.org|https://de.wiktionary.org/w/index.php?search=%s
Duden|https://www.duden.de|https://www.duden.de/suchen/dudenonline/%s
LEO; leo wörterbuch|https://dict.leo.org|https://dict.leo.org/englisch-deutsch/%s
dict.cc; dict cc|https://www.dict.cc|https://www.dict.cc/?s=%s
Amazon|https://www.amazon.de|https://www.amazon.de/s?k=%s
eBay; e bay|https://www.ebay.de|https://www.ebay.de/sch/i.html?_nkw=%s
Kleinanzeigen; ebay kleinanzeigen|https://www.kleinanzeigen.de|https://www.kleinanzeigen.de/s-%s/k0
Otto; otto versand|https://www.otto.de|https://www.otto.de/suche/%s/
Zalando|https://www.zalando.de|https://www.zalando.de/katalog/?q=%s
IKEA|https://www.ikea.com/de/de/|https://www.ikea.com/de/de/search/?q=%s
MediaMarkt; media markt|https://www.mediamarkt.de|https://www.mediamarkt.de/de/search.html?query=%s
Saturn|https://www.saturn.de|https://www.saturn.de/de/search.html?query=%s
Idealo|https://www.idealo.de|https://www.idealo.de/preisvergleich/MainSearchProductCategory.html?q=%s
Geizhals|https://geizhals.de|https://geizhals.de/?fs=%s
Alternate|https://www.alternate.de|https://www.alternate.de/listing.xhtml?q=%s
Thomann|https://www.thomann.de|https://www.thomann.de/de/search_dir.html?sw=%s
Etsy|https://www.etsy.com/de|https://www.etsy.com/de/search?q=%s
AliExpress; ali express|https://de.aliexpress.com|https://de.aliexpress.com/w/wholesale-%s.html
Temu|https://www.temu.com|
Vinted|https://www.vinted.de|https://www.vinted.de/catalog?search_text=%s
Lidl|https://www.lidl.de|https://www.lidl.de/q/search?q=%s
Aldi; aldi nord; aldi süd|https://www.aldi.de|
Rewe|https://www.rewe.de|https://www.rewe.de/suche/produkte?search=%s
Edeka|https://www.edeka.de|
Kaufland|https://www.kaufland.de|https://www.kaufland.de/s/?search_value=%s
dm; dm drogerie; dm drogeriemarkt|https://www.dm.de|https://www.dm.de/search?query=%s
Rossmann|https://www.rossmann.de|https://www.rossmann.de/de/search?text=%s
Obi|https://www.obi.de|https://www.obi.de/search/%s/
Bauhaus|https://www.bauhaus.info|https://www.bauhaus.info/suche/produkte?text=%s
Hornbach|https://www.hornbach.de|https://www.hornbach.de/s/%s
Tchibo|https://www.tchibo.de|
Thalia|https://www.thalia.de|https://www.thalia.de/suche?sq=%s
H&M; h und m|https://www2.hm.com/de_de|
Decathlon|https://www.decathlon.de|https://www.decathlon.de/search?Ntt=%s
Facebook; face book|https://www.facebook.com|https://www.facebook.com/search/top?q=%s
Facebook Marketplace; marketplace|https://www.facebook.com/marketplace|https://www.facebook.com/marketplace/search?query=%s
Messenger; facebook messenger|https://www.messenger.com|
Instagram; insta|https://www.instagram.com|https://www.instagram.com/explore/search/keyword/?q=%s
WhatsApp; whatsapp web; whats app|https://web.whatsapp.com|
Telegram; telegram web|https://web.telegram.org|
Signal|https://signal.org|
X; twitter; ex twitter|https://x.com|https://x.com/search?q=%s
Threads|https://www.threads.net|https://www.threads.net/search?q=%s
Mastodon|https://mastodon.social|
Bluesky; blue sky|https://bsky.app|https://bsky.app/search?q=%s
TikTok; tik tok|https://www.tiktok.com|https://www.tiktok.com/search?q=%s
Snapchat|https://www.snapchat.com|
Pinterest|https://www.pinterest.de|https://www.pinterest.de/search/pins/?q=%s
Reddit|https://www.reddit.com|https://www.reddit.com/search/?q=%s
LinkedIn; linked in|https://www.linkedin.com|https://www.linkedin.com/search/results/all/?keywords=%s
Xing|https://www.xing.com|
Discord|https://discord.com/app|
Slack|https://app.slack.com|
Microsoft Teams; teams|https://teams.microsoft.com|
Zoom|https://zoom.us|
Skype|https://web.skype.com|
Twitch|https://www.twitch.tv|https://www.twitch.tv/search?term=%s
Netflix|https://www.netflix.com|https://www.netflix.com/search?q=%s
Prime Video; amazon prime; amazon prime video|https://www.primevideo.com|https://www.primevideo.com/search?phrase=%s
Disney Plus; disney+|https://www.disneyplus.com|
RTL Plus; rtl+|https://plus.rtl.de|
Joyn|https://www.joyn.de|
WOW; sky|https://www.wowtv.de|
DAZN|https://www.dazn.com|
Apple TV|https://tv.apple.com|
Spotify|https://open.spotify.com|https://open.spotify.com/search/%s
SoundCloud; sound cloud|https://soundcloud.com|https://soundcloud.com/search?q=%s
Deezer|https://www.deezer.com|https://www.deezer.com/search/%s
Audible|https://www.audible.de|https://www.audible.de/search?keywords=%s
Vimeo|https://vimeo.com|https://vimeo.com/search?q=%s
ARD; ard mediathek; das erste|https://www.ardmediathek.de|https://www.ardmediathek.de/suche/%s
ZDF; zdf mediathek|https://www.zdf.de|https://www.zdf.de/suche?q=%s
Arte; arte mediathek|https://www.arte.tv/de|https://www.arte.tv/de/search/?q=%s
Tagesschau|https://www.tagesschau.de|https://www.tagesschau.de/suche#/all/1/?searchText=%s
Spiegel; spiegel online; der spiegel|https://www.spiegel.de|https://www.spiegel.de/suche/?suchbegriff=%s
Zeit; zeit online; die zeit|https://www.zeit.de|https://www.zeit.de/suche/index?q=%s
Süddeutsche; süddeutsche zeitung|https://www.sueddeutsche.de|https://www.sueddeutsche.de/news?search=%s
FAZ; frankfurter allgemeine|https://www.faz.net|https://www.faz.net/suche/?query=%s
Welt; die welt|https://www.welt.de|https://www.welt.de/suche?query=%s
Bild; bild zeitung; bild.de|https://www.bild.de|
Focus; focus online|https://www.focus.de|
Stern|https://www.stern.de|
n-tv; ntv; n tv|https://www.n-tv.de|https://www.n-tv.de/suche/?q=%s
WDR|https://www1.wdr.de|
NDR|https://www.ndr.de|
Deutschlandfunk|https://www.deutschlandfunk.de|
t-online; t online|https://www.t-online.de|
Handelsblatt|https://www.handelsblatt.com|
Heise; heise online|https://www.heise.de|https://www.heise.de/suche/?q=%s
Golem|https://www.golem.de|https://suche.golem.de/search.php?q=%s
ComputerBase; computer base|https://www.computerbase.de|https://www.computerbase.de/suche/?q=%s
Chip; chip online|https://www.chip.de|https://www.chip.de/suche/%s
Computer Bild|https://www.computerbild.de|
Hacker News|https://news.ycombinator.com|https://hn.algolia.com/?q=%s
The Verge|https://www.theverge.com|
BBC; bbc news|https://www.bbc.com|https://www.bbc.co.uk/search?q=%s
CNN|https://edition.cnn.com|https://edition.cnn.com/search?q=%s
New York Times; nytimes|https://www.nytimes.com|https://www.nytimes.com/search?query=%s
Guardian; the guardian|https://www.theguardian.com|
Kicker|https://www.kicker.de|https://www.kicker.de/suche?q=%s
Sportschau|https://www.sportschau.de|
Transfermarkt|https://www.transfermarkt.de|https://www.transfermarkt.de/schnellsuche/ergebnis/schnellsuche?query=%s
Wetter.com; wetter com|https://www.wetter.com|https://www.wetter.com/suche/?q=%s
Wetter Online; wetteronline|https://www.wetteronline.de|https://www.wetteronline.de/suche?q=%s
Deutscher Wetterdienst; dwd|https://www.dwd.de|
Deutsche Bahn; bahn; db; bahn.de; bahnauskunft|https://www.bahn.de|
Flightradar; flightradar24|https://www.flightradar24.com|
Booking; booking.com|https://www.booking.com|https://www.booking.com/searchresults.de.html?ss=%s
Airbnb; air bnb|https://www.airbnb.de|https://www.airbnb.de/s/%s/homes
TripAdvisor; trip advisor|https://www.tripadvisor.de|https://www.tripadvisor.de/Search?q=%s
Check24; check 24|https://www.check24.de|
Verivox|https://www.verivox.de|
Holidaycheck|https://www.holidaycheck.de|
Lufthansa|https://www.lufthansa.com|
OpenStreetMap; open street map|https://www.openstreetmap.org|https://www.openstreetmap.org/search?query=%s
ImmoScout; immobilienscout; immobilienscout24; immoscout24|https://www.immobilienscout24.de|
mobile.de; mobile de|https://www.mobile.de|
AutoScout; autoscout24|https://www.autoscout24.de|
StepStone|https://www.stepstone.de|
Indeed|https://de.indeed.com|https://de.indeed.com/jobs?q=%s
Arbeitsagentur; agentur für arbeit; arbeitsamt|https://www.arbeitsagentur.de|
Elster; finanzamt|https://www.elster.de|
DHL; dhl paket|https://www.dhl.de|
Deutsche Post|https://www.deutschepost.de|
Hermes Versand; hermes paket|https://www.myhermes.de|
PayPal; pay pal|https://www.paypal.com|
Sparkasse|https://www.sparkasse.de|
Finanzen.net|https://www.finanzen.net|https://www.finanzen.net/suchergebnis.asp?_search=%s
Web.de; web de|https://web.de|
GMX|https://www.gmx.net|
Outlook; outlook web; hotmail|https://outlook.live.com|
Yahoo|https://de.yahoo.com|https://de.search.yahoo.com/search?p=%s
Office; office 365; microsoft 365|https://www.office.com|
OneDrive|https://onedrive.live.com|
OneNote|https://www.onenote.com/notebooks|
Dropbox|https://www.dropbox.com|https://www.dropbox.com/search/personal?query=%s
iCloud; i cloud|https://www.icloud.com|
Apple|https://www.apple.com/de|https://www.apple.com/de/search/%s
Microsoft|https://www.microsoft.com/de-de|https://www.microsoft.com/de-de/search/explore?q=%s
Samsung|https://www.samsung.com/de|
GitHub; git hub|https://github.com|https://github.com/search?q=%s
GitLab|https://gitlab.com|https://gitlab.com/search?search=%s
Stack Overflow; stackoverflow|https://stackoverflow.com|https://stackoverflow.com/search?q=%s
PyPI|https://pypi.org|https://pypi.org/search/?q=%s
npm|https://www.npmjs.com|https://www.npmjs.com/search?q=%s
Notion|https://www.notion.so|
Trello|https://trello.com|https://trello.com/search?q=%s
Asana|https://app.asana.com|
Figma|https://www.figma.com|
Canva|https://www.canva.com|https://www.canva.com/search?q=%s
Miro|https://miro.com|
Adobe|https://www.adobe.com/de|
WordPress|https://wordpress.com|
Cloudflare|https://dash.cloudflare.com|
Hetzner|https://www.hetzner.com|
Strato|https://www.strato.de|
IONOS|https://www.ionos.de|
Lexware; lexware office; lexoffice|https://app.lexware.de|
DATEV|https://www.datev.de|
Unsplash|https://unsplash.com|https://unsplash.com/s/photos/%s
Pixabay|https://pixabay.com/de/|https://pixabay.com/de/images/search/%s/
Pexels|https://www.pexels.com/de-de/|https://www.pexels.com/de-de/suche/%s/
Chefkoch|https://www.chefkoch.de|https://www.chefkoch.de/rs/s0/%s/Rezepte.html
Gutefrage; gute frage|https://www.gutefrage.net|https://www.gutefrage.net/home/suche?query=%s
Lieferando|https://www.lieferando.de|
IMDb; i m d b|https://www.imdb.com|https://www.imdb.com/find/?q=%s
Goodreads|https://www.goodreads.com|https://www.goodreads.com/search?q=%s
Strava|https://www.strava.com|
Komoot|https://www.komoot.com/de-de|
Duolingo|https://www.duolingo.com|
Udemy|https://www.udemy.com|https://www.udemy.com/courses/search/?q=%s
Steam Shop; steam store|https://store.steampowered.com|https://store.steampowered.com/search/?term=%s
Speedtest; speed test|https://www.speedtest.net|
Archive.org; internet archive|https://archive.org|https://archive.org/search?query=%s
Brepper; Prepper; Breper; Bräpper|https://brepper.com|""".splitlines()
