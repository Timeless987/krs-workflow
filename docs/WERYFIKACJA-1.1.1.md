# Weryfikacja poprawek — 1.1.1

Zapis historyczny. Pierwsza macierz GitHub Actions ujawniła błąd kodowania konsoli Windows; poprawka jest w [wydaniu 1.1.2](WERYFIKACJA-1.1.2.md). Poniższe wyniki lokalne pozostają dowodami wersji 1.1.1.

Data: 26.09.2026. Wdrożenie czterech ustaleń audytu na polecenie Pawła. To raport wykonanych napraw i regresji; nie nowy niezależny audyt.

## Zmiany i odbiór

| Ustalenie | Zmiana | Dowód |
| --- | --- | --- |
| AUD-I-001: zakończenie po nieudanym ponownym imporcie | Eksport odrzuca nieukończony import i zachowuje przyczynę NEEDS_INPUT. Po poprawieniu wyboru kolumny przebieg może być ukończony. | Test dla wcześniejszego poprawnego KRS oraz dla wcześniejszego odrzutu: PASS |
| AUD-I-002: scalanie nieznanych okresów | EMPTY/AMBIGUOUS zachowują tożsamość źródła i pozycji; sam identyczny tekst nie wystarcza do scalenia. Jednoznaczne duplikaty nadal są łączone. | Cztery pozycje pozostają czterema, dla pustego i nieczytelnego tekstu: PASS; dotychczasowa regresja: PASS |
| AUD-I-003: EXPORTING po restarcie eksportu częściowego | Trwale zapisany stan powrotu, stabilny status wydania, uprzątnięcie własnych niedokończonych eksportów pod blokadą. Przyczyna odmowy dostępu pozostaje zachowana. | Restart częściowy → PAUSED → pobranie → COMPLETED: PASS; restart przy 403 zachowuje NEEDS_INPUT: PASS |
| AUD-I-004: brak kontroli zasobów reparse | Preflight docelowego wolumenu, sprawdzanie kopiowania, kopia bazy przez SQLite backup, kontrola pamięci i dysku podczas interpretacji. Cel jest udostępniany dopiero po zakończeniu kopii roboczej. | Brak miejsca, brak metryk, limit w trakcie kopiowania i parsowania oraz udany przebieg: PASS |

Nowe przypadki najpierw odtworzyły błędy wersji 1.1.0. Po poprawkach **36 testów przeszło**: wcześniejsze 29 oraz siedem nowych metod regresyjnych z dodatkowymi wariantami. [Log](../verification/v1.1.1/unit-tests.log), [testy poprawek](../tests/test_audit_fixes.py).

## Sprawdzenie zainstalowanej paczki

Wheel `krs_workflow-1.1.1-py3-none-any.whl` ma SHA-256 `9ba091803536324340d2659a46f0171f8cebfa852fc35c35a313ebe26fce363b`. [Hashe źródeł](../verification/v1.1.1/code-hashes.json). Pliki Python w wheel porównano bajt po bajcie z badanym kodem.

Zainstalowaną paczkę uruchomiono poza katalogiem projektu, z opcją Python `-I`, na macOS arm64 / Python 3.14.2. Smoke test dla CSV, TXT i XLSX: **PASS**. Reparse i eksport danych testowych także zakończyły się poprawnie; wynik `COMPLETED_WITH_EXCEPTIONS` jest oczekiwany, ponieważ dane smoke zawierają celowy odrzut. Pomiar szczytowego RSS reparse: **60 440 576 B**. [Wynik instalacji](../verification/v1.1.1/installed-result.json).

Testy były offline, bez zapytań do API KRS. Scenariusze progów zasobów korzystają z kontrolowanych metryk; smoke i udany reparse wykorzystują rzeczywiste metryki systemowe. Testy nie dowodzą pokrycia wszystkich wariantów API.

## Repozytorium i inne komputery

Repozytorium zawiera workflow GitHub Actions dla Windows, macOS i Linux, na Python 3.11 i 3.14. Bieżący wynik macierzy należy sprawdzić w zakładce **Actions**. Sam plik workflow nie jest dowodem zaliczenia testu. Na komputerze docelowym nadal wykonaj `smoke` po instalacji.

Wolumen produkcyjny nie jest ustalony i nie ma limitu 100 tys. rekordów. W tej poprawce nie powtarzano szerokiego benchmarku: zmiany zweryfikowano celowanymi testami stanów, interpretacji, zasobów i instalacji. Wcześniejszy pomiar 1 000 syntetycznych rekordów dotyczył wersji 1.1.0; nie przenosi automatycznie kwalifikacji na nieznany eksport EMIS. Przed pełnym przebiegiem ustal rzeczywisty wolumen, wykonaj pilot i kwalifikację według kontraktu.

Starsze RAW można przeliczyć przez `reparse`; wcześniejsze oceny nie zmieniają się automatycznie po aktualizacji. Pełne źródła, bazy pilota i lokalne raporty audytu pozostają poza repozytorium dystrybucyjnym.
