# Kontrakt weryfikacji — projekt KRS 1.1

Status: część projektu 1.1 zatwierdzonego przez Pawła 26.09.2026. Reguły projektowe i progi odbioru; nie są wynikami testów gotowego programu. Obowiązuje razem z [dokumentem projektowym](dokument-projektowy.md).

## 1. Źródła reguł parsera

Pozyskano 6 odpowiedzi HTTP 200 z oficjalnego API: aktualny i pełny odpis dla KRS `0000023302`, `0000006865` oraz `0000004048`. Lokalny manifest `work/design-v1.1/api-curl/manifest.json` zawiera adresy, daty, rozmiary i SHA-256; pozostaje poza repozytorium dystrybucyjnym. Repozytorium zawiera [pochodzenie zminimalizowanych fixture'ów](../tests/fixtures/provenance.json). RAW jest lokalny, z uprawnieniami 0600; do opisu wchodzą wyłącznie struktury i wzmianki. Próbka jest celowa, nie dowodzi pokrycia wszystkich wariantów KRS.

| Lokalny wariant | Potwierdzona struktura | Podstawa |
| --- | --- | --- |
| `P_CURRENT_V1` | `odpis.rodzaj = Aktualny`; `naglowekA`; `dane.dzial3`; lista wzmianek zawiera obiekty z tekstem `zaOkresOdDo` | Dwa pierwsze KRS, odpis aktualny |
| `P_FULL_V1` | `odpis.rodzaj = Pełny`; `naglowekP`; `dane.dzial3`; lista wzmianek zawiera obiekty z listą `pozycja`; każda pozycja ma `zaOkresOdDo` i w obserwowanych przykładach `nrWpisuWprow` | Dwa pierwsze KRS, odpis pełny |
| `P_CURRENT_V1_OMISSIONS` | Dział 3 i blok jednostkowy istnieją; lista rocznych SF istnieje, klucz opinii jest pominięty; cały blok skonsolidowany jest pominięty | KRS `0000004048`, odpis aktualny |
| `P_FULL_V1_OMISSIONS` | Analogiczne pominięcia jak wyżej; istniejące wpisy SF mają strukturę `pozycja` | KRS `0000004048`, odpis pełny |

To lokalne identyfikatory kontraktu, a nie wersje schematu ogłoszone przez MS. Rejestr S i inne warianty wymagają własnych utrwalonych, opisanych przykładów przed aktywacją. Fixture'y stanowią przyszły materiał odbiorowy; etykiety ręcznie określił Codex na podstawie odczytu JSON, bez niezależnej kalibracji specjalistycznej.

Nazwy ścieżek:

- blok jednostkowy: `odpis.dane.dzial3.wzmiankiOZlozonychDokumentach`;
- blok skonsolidowany: `odpis.dane.dzial3.sprawozdaniaGrupyKapitalowej`;
- klucz badania w obu blokach: `wzmiankaOZlozeniuOpiniiBieglegoRewidentaSprawozdaniaZBadania`;
- pełny odpis: przejść przez wszystkie elementy listy badania i wszystkie elementy każdej listy `pozycja`; nie wybierać tylko pierwszej pozycji.

## 2. Zamknięte reguły odczytu i braków (KRS-009, KRS-019, KRS-020)

Najpierw wymagamy HTTP 200, poprawnego JSON, obiektów `odpis`, właściwego nagłówka i `dane`, zgodnego rodzaju odpisu, rejestru oraz dokładnego KRS. Konflikt tożsamości odrzuca całą odpowiedź. Tolerancja braków poniżej nie może omijać tej bramki.

| Obserwacja | Decyzja lokalna o źródle |
| --- | --- |
| Brak `dzial3`, `null`, lista/tekst zamiast obiektu | `UNSUPPORTED_SCHEMA`; nie wolno uznać tego za poprawną pustkę |
| Brak bloku jednostkowego lub niewłaściwy typ któregokolwiek obecnego bloku | Niepełny odczyt; zachować poprawne dodatnie wzmianki z pozostałego bloku |
| Blok skonsolidowany pominięty przy poprawnym wariancie z działem 3 i rozpoznanym blokiem jednostkowym | Dopuszczalne pominięcie według zaobserwowanych wariantów `*_OMISSIONS`; zero wzmianek skonsolidowanych w tym źródle |
| Klucz badania pominięty w poprawnym bloku jednostkowym zawierającym poprawną listę `wzmiankaOZlozeniuRocznegoSprawozdaniaFinansowego` | Dopuszczalne pominięcie według `*_OMISSIONS`; zero wzmianek jednostkowych w tym źródle |
| Klucz badania pominięty w innym kontekście; pusty obiekt bloku bez rozpoznanych pól | Niewspierany wariant, bez automatycznej klasyfikacji negatywnej |
| Klucz badania istnieje i ma wartość `[]` w poprawnym rozpoznanym bloku | Poprawna pusta lista. To reguła kontraktu wynikająca z typu kolekcji; jej granicę sprawdzamy syntetycznie, nie twierdzimy, że wystąpiła w pobranej próbce |
| Klucz badania ma `null`, obiekt lub tekst zamiast listy | Niepełny odczyt, `UNSUPPORTED_SCHEMA` |
| Aktualny: element zawiera `zaOkresOdDo` typu string, także pusty | Wzmianka potwierdzona; pusty tekst → `EMPTY`, daty `null`, wyjątek okresu |
| Pełny: element zawiera niepustą listę `pozycja`, której element ma `zaOkresOdDo` typu string | Potwierdzić każdą poprawną pozycję, zapisać pełną ścieżkę JSON oraz dostępne metadane wpisu |
| Brak pola okresu, błędny typ elementu/pozycji albo pusta `pozycja` | Uszkodzony element, nie tworzyć z niego fikcyjnej wzmianki; zachować poprawne elementy, kompletność `PARTIAL` |
| Tekst okresu istnieje, ale parser dat nie rozpoznaje zakresu | Wzmianka pozostaje dodatnia; `AMBIGUOUS`, daty `null`, bez kategorycznego przypisania roku |
| Nieznane pola poza ścieżkami używanymi do tożsamości i wzmianek | Można pominąć przy zachowaniu RAW; nie zmieniają wyniku same przez swoją obecność |

`NO_MENTION_IN_CHECKED_SOURCE` wymaga rozliczenia obu endpointów w każdym wybranym rejestrze i poprawnego odczytu wszystkich wymaganych bloków zgodnie z tabelą. HTTP 204/404, awaria, nieznany wariant i niepełny odczyt bez dodatniego dowodu dają `UNDETERMINED`. Jeżeli przynajmniej jeden poprawny element potwierdza wzmiankę, wynik to `MENTION_CONFIRMED`; problemy pozostałych źródeł lub elementów pozostają jako `PARTIAL` i wyjątki. Nie wykonujemy fuzzy dopasowania nazw lub KRS.

Dopuszczalne pominięcia znaczą wyłącznie brak klucza w pobranym wspieranym wariancie. Poprawny składniowo dokument, z którego źródło usunęło całe pole, może być nieodróżnialny od legalnego pominięcia; sam parser nie dowodzi kompletności danych rejestru.

Stan wpisu jest osobnym polem. Obecność w aktualnym odpisie potwierdza aktualną wzmiankę. Samo wystąpienie w pełnym odpisie nie oznacza wykreślenia. Regułę rozpoznawania wykreślonych pozycji wolno aktywować po pozyskaniu i opisaniu rzeczywistej takiej pozycji; wcześniej używamy `nieustalony` i wyjątku jakości. Nie zgadujemy znaczenia nieznanych metadanych. Scenariusz historii wykreślenia musi mieć taki dowód przed odbiorem parsera pełnego.

Dowód wykonawczy z 26.09.2026: w odpisach pełnych KRS `0000011358` i `0000012515` pozycje badania zawierają `nrWpisuWykr` odpowiednio `34` i `82`; odpowiadające pozycje `naglowekP.wpis` opisują wykreślenie z KRS. Utrwalono je w przebiegu `work/implementation-v1.1/history-live`, a zminimalizowane fixture'y oraz hashe pochodzenia w `tests/fixtures`. Parser może oznaczyć pozycję jako `historyczny`, jeżeli dodatni numer `nrWpisuWykr` wskazuje istniejący wpis nagłówka. Nieznany numer/typ daje wyjątek, a sam brak tego pola nie dowodzi aktualności. Historycznej pozycji nie scala się z aktualną wyłącznie na podstawie okresu.

Scalanie: identyczny KRS, zakres SF i jednoznacznie ten sam okres mogą tworzyć jedną logiczną wzmiankę, ale wszystkie teksty, ścieżki, źródła i metadane stanów pozostają zachowane. Sprzeczne daty lub stan to wyjątek, bez arbitralnego nadpisania.

## 3. Przenośny profil zasobów (KRS-015, KRS-016, KRS-017)

Kod uruchamia się na komputerze wykonawczym. Preflight zapisuje system, architekturę, wersję Pythona i zależności, dostępną pamięć oraz wolne miejsce na każdym wolumenie używanym przez bazę, RAW i eksport. Pomiar przez bibliotekę przenośną między Windows/macOS/Linux; brak możliwości pomiaru daje `NEEDS_INPUT` z konkretną przyczyną. Nie odwołujemy się do parametrów komputera, na którym napisano projekt.

Poniższe wartości to **proponowane ustawienia inżynierskie**, a nie pomiar wydajności ani wymagania konkretnej marki sprzętu. Są konfigurowalne przed przebiegiem i zamrażane w manifeście; zmiana progów wymaga nowej próby odbiorowej, nie zmiany wyniku zakończonego testu.

| Parametr | Domyślna propozycja / warunek |
| --- | --- |
| `max_rss_mib` | 1 024 MiB dla całego drzewa procesów programu; próbki co najwyżej co 1 s; odbiór dotyczy maksimum zmierzonego tą metodą |
| `min_free_disk_mib` | 2 048 MiB rezerwy na każdym używanym wolumenie |
| `max_run_disk_mib` | Wymagany dodatni budżet przed dużym przebiegiem i testem skali; wybierany na podstawie wolnego miejsca i szacunku po pilocie, nie stała liczba GB w kodzie |
| `resume_deadline_s` | 60 s od uruchomienia do poprawnego odtworzenia kolejki, bez oczekiwania na zapisane `Retry-After` i bez pierwszego żądania sieciowego |
| `N_test` | Dodatnia liczba unikalnych KRS zadana w manifeście testu. Brak stałego limitu ani obowiązku 100 tys. |

Preflight odmawia startu przy dostępnej pamięci poniżej zadeklarowanego budżetu programu albo niewystarczającym miejscu. W trakcie pracy osiągnięcie limitu RSS, budżetu dysku lub rezerwy miejsca wstrzymuje nowe żądania, domyka możliwy checkpoint i daje `PAUSED` z kodem zasobu. Jeżeli checkpoint lub dowód nie może zostać zapisany, wynik to `FAILED`. Sprawdzenie miejsca następuje przed żądaniem, przed zapisem i podczas strumieniowego odbioru. Rezerwa przed żądaniem uwzględnia limit 50 MiB odpowiedzi, plik tymczasowy i zapis archiwum; eksport wymaga miejsca także na plik tymczasowy.

Po pilocie liczymy prognozę osobno dla RAW, bazy i eksportu: liczba pozostałych rekordów/zapytań × zaobserwowane rozmiary na rekord/odpowiedź, z jawnym zapasem zapisanym w manifeście. Raport pokazuje użyte statystyki i współczynnik zapasu. To prognoza oparta na próbce; dopuszczenie startu nie wyłącza kontroli miejsca w czasie pracy. Jeżeli budżet jest za mały, program pokazuje brakującą przestrzeń i pozostaje `PAUSED`; nie zmniejsza zakresu danych ani nie kasuje dowodów.

## 4. Odbiór skali i przenośności

Przed uruchomieniem testu zamrozić manifest z `N_test`, profilem zasobów, rozmiarem i rozkładem fixture'ów oraz expected counts. Każdy syntetyczny KRS ma własne odpowiedzi z właściwym identyfikatorem, aby deduplikacja RAW nie ukryła wzrostu danych. Generowanie wejść, import i eksport są strumieniowe; pojedynczy duży odpis jest osobnym przypadkiem granicznym. W symulatorze pomijamy czas sieci i używamy kontrolowanego zegara, ale weryfikujemy logiczne odstępy i limity żądań.

KRS-015 przechodzi wyłącznie wtedy, gdy:

1. Wszystkie `N_test` KRS i wszystkie wejściowe wiersze są rozliczone, liczby prób odpowiadają zamrożonym scenariuszom; brak niezamierzonego limitu/obcięcia danych.
2. Zmierzony RSS i zużycie dysku mieszczą się w profilu; zapisano maksimum RSS, rozmiar RAW/bazy/eksportu, czas importu, przetwarzania i eksportu.
3. Przerwanie po zapisanym RAW i przed transakcją, a następnie restart, nie zmienia expected counts i nie tworzy logicznych duplikatów; czas odbudowy spełnia `resume_deadline_s`.
4. Pierwszy stale błędny KRS nie blokuje późniejszych, a granica zasobu wymusza `PAUSED`/`FAILED` zgodnie z regułą, bez pozornego zakończenia.

Przed EMIS test kwalifikuje **wyłącznie zapisany wolumen i rozkład wejść**. Po imporcie EMIS wymagamy na docelowym środowisku `N_test ≥ N_valid_unique`, pokrycia co najmniej rzeczywistego `N_rows` przy mapowaniu duplikatów/odrzutów oraz rozmiarów odpowiedzi odniesionych do pilota. Wcześniejszy test wystarcza, jeżeli obejmuje ten zakres i to samo środowisko/profil. Większy plik lub istotnie większe odpowiedzi wymagają rozszerzenia próby; nie są zakazane przez kod.

Przenośność sprawdzamy w świeżym środowisku wirtualnym: instalacja z przypiętych zależności, import wszystkich formatów, dwa odpisy z fixture'ów, restart i eksport do katalogu zawierającego spacje oraz znaki Unicode. Pliki wskazywane parametrami, rozdzielacz ścieżek przez `pathlib`, czas trwały w UTC, blokada procesu działająca na danym systemie. Wydanie zapisuje macierz rzeczywiście sprawdzonych wersji systemu i Pythona. Deklaracja projektowa Windows/macOS/Linux nie jest dowodem wykonania testu na każdym systemie; przed uruchomieniem na innym komputerze obowiązuje smoke test na nim.

## 5. Scenariusze zamykające poprawki projektu

| Ustalenie | Wejście i stan początkowy | Oczekiwany wynik |
| --- | --- | --- |
| AUD-001 / KRS-019 | Aktualny dodatni za 2025, pełny dodatkowo za 2020 | Dwa endpointy wykonane; oba okresy zachowane |
| AUD-001 / KRS-019 | Aktualny poprawnie pusty, pełny dodatni | `MENTION_CONFIRMED`, bez przedwczesnego zakończenia po aktualnym |
| AUD-001 / KRS-019 | Ta sama jednoznaczna wzmianka w obu | Jedna logiczna wzmianka, dwie referencje źródłowe |
| AUD-002 / KRS-009 | Rzeczywisty wariant `*_OMISSIONS` dla obu odpisów | `NO_MENTION_IN_CHECKED_SOURCE`, kompletność wybranego planu; brak twierdzenia o nieprzeprowadzeniu badania |
| AUD-002 / KRS-009 | Kopia fixture'u z usuniętym działem 3 lub `null` zamiast bloku | `UNDETERMINED`; przy poprawnym dodatnim drugim źródle `MENTION_CONFIRMED` + `PARTIAL` |
| AUD-003 / KRS-003 | Jeden wiersz `INVALID_INPUT`, drugi KRS `RESOLVED` | Dwa wiersze rozliczone, `COMPLETED_WITH_EXCEPTIONS`, odrzut w eksporcie |
| AUD-003 / KRS-003 | Poprawny duplikat, oba źródła kompletne, brak innych wyjątków | Jeden plan KRS, wszystkie mapowania, `COMPLETED` |
| AUD-004 / KRS-015 | Zadany `N_test` i profil przeniesione na inny komputer | Preflight i pomiary lokalnych zasobów, PASS tylko dla zadanych progów; brak zależności od sprzętu Pawła |

Powyższe przypadki określają kontrakt testów. W chwili zatwierdzenia projektu potwierdzono struktury sześciu odpowiedzi i spójność reguł projektu. Wyniki testów implementacji oraz poprawek po audycie zapisano oddzielnie w [raporcie weryfikacji 1.1.1](WERYFIKACJA-1.1.1.md).

Pełne RAW i manifest projektowy w `work/` pozostają lokalnymi dowodami projektu. Repozytorium przenośne zawiera zminimalizowane fixture'y z hashami pochodzenia oraz kompaktowe dowody testów w `verification/v1.1.1`; nie zawiera katalogu `work/` ani historycznej bazy pilota.
