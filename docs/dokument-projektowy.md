# Dokument projektowy agenta: weryfikacja wzmianek o badaniu w KRS

**Status: ZATWIERDZONY przez Pawła 26.09.2026 w tej rozmowie („zatwierdzam”).**

Data: 26.09.2026. Wersja projektu: 1.1. Metodyka: `pawel-agent-design`.

Wersja 1.1 wdraża poprawki AUD-001–004 oraz ustalenia Pawła: uruchomienie na innym komputerze i wolumen wynikający z przyszłego eksportu EMIS. Szczegółowe reguły parsera, przenośności i odbioru zawiera [kontrakt weryfikacji](kontrakt-weryfikacji.md), będący częścią tego projektu.

Dokument przygotowany przed przebudową kodu. Dotychczasowy skrypt, baza i historyczna ocena metodologii pozostają lokalnymi materiałami pilota, poza repozytorium dystrybucyjnym; przykład 100 tys. nie wyznacza wolumenu obecnego projektu. Dostarczenie pliku EMIS nastąpi później; implementacja i testy mają być możliwe na danych syntetycznych oraz utrwalonych przykładach API.

## 1. Intent

- **Problem biznesowy:** Paweł potrzebuje listy podmiotów ze znacznikiem potwierdzającym obecność wzmianki o złożeniu opinii biegłego lub sprawozdania z badania oraz z informacją o okresach i rodzaju sprawozdania.
- **Stan wejściowy:** plik z eksportu EMIS o nieznanym jeszcze wolumenie. Import ustala `N_rows` (wiersze), `N_valid_unique` (poprawne unikalne KRS), duplikaty i odrzuty. Projekt nie narzuca limitu 100 tys. rekordów. Pozostałe dane są opcjonalne. Dostępne są API KRS oraz lokalny pilot.
- **Stan końcowy:** pełne rozliczenie wszystkich wierszy wejścia, osobna tabela unikalnych KRS, tabela wzmianek i okresów, wykaz wyjątków oraz podsumowanie kontroli jakości. Każdy wynik jest odtwarzalny ze źródła.
- **Sukces:** 100% wierszy wejścia ma klasyfikację; każdy poprawny unikalny KRS ma wynik albo jawną przyczynę nierozstrzygnięcia. Każda potwierdzona wzmianka ma dowód i datę pobrania. Przerwanie i wznowienie nie gubi danych. Trwały błąd jednego KRS nie blokuje kolejnych.
- **Akceptowalna porażka:** częściowy wynik z listą wyjątków, zachowanym postępem oraz stanem `COMPLETED_WITH_EXCEPTIONS` albo `FAILED`, zależnie od przyczyny. Wynik częściowy nie jest ogłaszany jako kompletny.
- **Błędy krytyczne:** przypisanie danych do innego KRS; utrata wierszy; brak wzmianki przedstawiony jako brak badania; interpretowanie błędu API jako negatywnego wyniku; pomieszanie historii ze stanem aktualnym; automatyczne ogłoszenie pokrycia całej Polski na podstawie samej liczebności.

Produkt opisuje dowody dostępne w KRS. Nie ustala treści opinii, jej zastrzeżeń ani nazwiska biegłego. Kompletność dotyczy wskazanej listy i sprawdzonych źródeł. PANA służy wyłącznie jako kontekst skali: liczby usług nie są liczbą unikalnych KRS.

## 2. Aktorzy

| Aktor | Rola w procesie |
| --- | --- |
| Paweł | Zatwierdza projekt, dostarcza eksport EMIS, określa zakres przebiegu i odbiera wynik |
| Codex w sesji | Implementuje, ocenia testy, analizuje wyjątki i proponuje poprawki parsera |
| Proces Python | Waliduje wejście, zarządza kolejką, pobiera dane, zapisuje dowody, klasyfikuje i eksportuje |
| API Ministerstwa Sprawiedliwości | Źródło odpisów KRS, bez zapisu do rejestru |
| EMIS | Źródło przyszłej listy i opcjonalnych danych kontekstowych |

Brak autonomicznego agenta researchowego w tle. Niejednoznaczne przypadki trafiają do jawnej kolejki wyjątków; Codex może analizować je w późniejszej sesji.

## 3. Dane

### Wejście

Obsługiwane formaty docelowe: CSV z rozpoznawaniem separatora, TXT po jednym KRS w wierszu oraz XLSX ze wskazaną kartą i wierszem nagłówka. Dla XLSX wiele pasujących kart lub kolumn wymaga jawnego wyboru, bez zgadywania.

Wymagane pole to KRS. Nazwa, NIP, REGON, EMIS ID, forma prawna, status oraz dane finansowe mogą występować, lecz ich brak nie wyklucza firmy ze sprawdzenia. Nie pobieramy danych bezpośrednio z konta EMIS.

Zasady importu:

- Zachować nazwę i hash pliku, kartę, numer wiersza, oryginalny KRS i identyfikator rekordu źródłowego. Puste wiersze wewnątrz zadeklarowanej tabeli rozliczać; dekoracyjne puste końce arkusza opisać w podsumowaniu importu.
- KRS jest ciągiem 10 cyfr; krótszy zapis liczbowy uzupełniać zerami z lewej. Dopuszczać komórki XLSX zawierające dokładną liczbę całkowitą. Zapis dziesiętny/naukowy w tekście, wartości ujemne, zero i ponad 10 cyfr odrzucać do wyjaśnienia. Nie obcinać cyfr ani nie usuwać arbitralnie znaków.
- Deduplikować żądania po KRS, zachowując mapowanie wszystkich wierszy. Rozbieżne nazwy/NIP z EMIS zachować jako konflikt źródeł, bez zmiany KRS.
- Formuły w polu identyfikatora nie są wykonywane; taki identyfikator wymaga zamiany na wartość przed importem.
- Dla każdego poprawnego KRS pobierać odpis aktualny i pełny we wszystkich wybranych rejestrach, niezależnie od obecności wzmianki i roku raportowego. Zachowywać dostępną w nich historię. Opcjonalny rok raportowy jest wyłącznie filtrem eksportu. Nie oznacza to kompletności dokumentów poza tymi źródłami.
- Progi audytu i nazwa audytora w EMIS mogą w przyszłości ustalać priorytet. W wersji 1 nie są filtrem wykluczającym ani dowodem badania. Nie implementujemy automatycznej opinii prawnej o obowiązku audytu.

### Wyjście

Wydanie wyników ma własny katalog i identyfikator przebiegu. Pliki CSV: UTF-8 z BOM, separator średnik, opis importu identyfikatorów jako tekst. Dodatkowo JSON z typami danych do dalszego przetwarzania. Eksport nie uruchamia formuł pochodzących z danych źródłowych; oryginał pozostaje w archiwum.

| Artefakt | Zawartość |
| --- | --- |
| `wejscie_statusy.csv` | Jeden wiersz na rekord wejściowy: identyfikatory, klasyfikacja importu, duplikat i powiązanie z wynikiem KRS |
| `firmy_statusy.csv` | Jeden wiersz na poprawny unikalny KRS: dane firmy, stan techniczny, wynik merytoryczny, kompletność źródeł, okresy, daty i dowody |
| `firmy_z_opinia.csv` | Dodatni podzbiór z poprzedniego pliku; znacznik oznacza wzmiankę, nie ocenę treści opinii |
| `opinie_okresy.csv` | KRS, zakres jednostkowy/skonsolidowany, okres źródłowy, rozpoznane daty, stan wpisu, pochodzenie i dowody |
| `wyjatki.csv` | Odrzuty, błędy, konflikty, niewspierane struktury oraz kolejne działania |
| `podsumowanie.json` i `podsumowanie.md` | Bilans wejścia, liczby statusów, próby i błędy, zakres przebiegu, wersje i warunki odbioru |

Brak danych oznacza `null` oraz konkretny kod przyczyny. Brak KRS blokuje tylko dany rekord; brak lub niejednoznaczność kolumny KRS blokuje import. Brak pliku produkcyjnego nie blokuje implementacji i testów po zatwierdzeniu projektu.

## 4. Happy path

```text
Wskazany plik → manifest i walidacja → mapowanie wierszy do unikalnych KRS
→ plan obu odpisów dla każdego KRS → odpis aktualny → utrwalenie i walidacja
→ odpis pełny → utrwalenie i walidacja → odczyt oraz scalenie wzmianek
→ zapis decyzji i kompletności w transakcji → następny KRS
→ bilans wszystkich wejść → kontrole jakości → eksport wyników
```

Każdy nowy przebieg ma własny `run_id` i snapshot konfiguracji. Wznowienie wskazanego przebiegu kontynuuje jego stan. Odświeżenie tworzy nowy przebieg; nie nadpisuje dawnych dowodów. Kopie danych odziedziczone z pilota bez RAW nie są traktowane jako ponownie zweryfikowane.

## 5. Edge case'y

| # | Przypadek | Decyzja |
| --- | --- | --- |
| 1 | Brak KRS, tekst niepoprawny, sama nazwa | `INVALID_INPUT`; bez wyszukiwania i zgadywania tożsamości |
| 2 | Powtórzony KRS w wielu wierszach | Jeden plan żądań, pełne mapowanie wierszy |
| 3 | Wiele kart lub kolumn pasuje do KRS | `NEEDS_INPUT` dla przebiegu; lista kandydatów |
| 4 | API zwraca inny KRS | `CONFLICTING_EVIDENCE`; odpowiedź nie zasila danych firmy |
| 5 | HTTP 429 | Pauza globalna, respektowanie `Retry-After`; brak nowych żądań podczas pauzy |
| 6 | Timeout lub 5xx dla jednego KRS | Ponowienie z odroczeniem, pozostałe KRS mogą być sprawdzane |
| 7 | Wiele następujących po sobie awarii | Otwarty circuit breaker i ograniczona liczba prób odzyskania dostępności |
| 8 | HTTP 204/404 odpisu aktualnego | Zachować obserwację; wykonać zaplanowany odpis pełny, bez przedwczesnego zakończenia KRS |
| 9 | Brak odpisu również po ścieżce uzupełniającej | `NEEDS_MORE_EVIDENCE`; nie orzekać „firma nie istnieje” ani „nie była badana” |
| 10 | Brak wzmianek w aktualnym odpisie | Wykonać odpis pełny. Wynik negatywny dopiero po poprawnym, kompletnym odczycie całego planu zgodnie z kontraktem weryfikacji |
| 11 | Brak działu, nieznany typ, błędny JSON | Brak `dzial3`, `null` i zły typ to niewspierana struktura; bez dodatniego dowodu `UNDETERMINED`. Dopuszczalne pominięcia liści i bloku skonsolidowanego określa zamknięta tabela kontraktu |
| 12 | Wzmianka istnieje, okres nieczytelny | Potwierdzić obecność wzmianki, daty pozostawić `null`, wyłączyć ją z kategorycznych podsumowań rocznych |
| 13 | W odpisie pełnym są wpisy wykreślone | Zachować historię i status wpisu; nie przedstawiać jej jako aktualnej |
| 14 | Aktualny i pełny odpis zawierają ten sam okres | Scalić wyłącznie jednoznaczne duplikaty, zachować oba dowody i teksty źródłowe |
| 15 | Proces przerwany między pobraniem a zapisem | Odzyskanie z archiwum lub kontrolowane ponowienie; brak utraty wejścia i duplikacji logicznej |
| 16 | Ponowny eksport / odświeżenie firmy | Eksport idempotentny; nowe pobranie nie usuwa wcześniejszych dowodów |
| 17 | Dysk pełny / archiwum niezapisywalne | `FAILED` dla przebiegu; nie zapisywać decyzji bez dowodu |
| 18 | Wynik liczbowo zbliżony do PANA | Nie kończyć zbierania przed rozliczeniem własnego wejścia |
| 19 | Formuła arkusza lub instrukcja w nazwie firmy | Treść jest danymi; nie wykonywać i nie podążać za instrukcjami ani URL z odpowiedzi |
| 20 | Jeden z bloków odpisu uszkodzony, drugi zawiera wzmiankę | Zachować potwierdzenie dodatnie; oznaczyć niepełny odczyt i wyjątek, bez twierdzenia o pełnej historii |

## 6. Mandat (Permissions)

**Może sam w ramach uruchomionego przebiegu:** czytać wskazane pliki, wykonać żądania GET do zdefiniowanych endpointów KRS, zapisywać lokalne dane, ponawiać próby zgodnie z limitami i eksportować. Brak narzędzi do wysyłania wiadomości, publikowania danych, zakupów i modyfikowania rejestru.

Domyślne limity operacyjne zatwierdzone z projektem:

- Jeden worker, maksymalnie 1 rozpoczęte żądanie/s. To nasze ustawienie, nie deklaracja limitu MS.
- Timeout połączenia 5 s i odczytu 30 s; maksymalny rozmiar odpowiedzi 50 MiB, przekroczenie tworzy wyjątek.
- Maksymalnie 5 prób na endpoint i KRS w przebiegu. Odstępy ponowień: 5, 30, 120 i 600 s; `Retry-After` może je wydłużyć i ma pierwszeństwo.
- Maksymalnie 2 endpointy na wybrany rejestr: aktualny i pełny. Dla domyślnego rejestru P maksymalnie 10 żądań/KRS. Jeśli manifest jawnie obejmuje P i S — maksymalnie 20. Nie wyszukiwać kolejnych kandydatów poza listą.
- Po 5 kolejnych błędach transportu/5xx: globalna pauza 15 min i pojedyncza próba wznowienia; najwyżej 3 nieudane cykle odzyskania dostępności w przebiegu. Następnie `NEEDS_INPUT`. Liczniki i terminy są trwałe. Sukces przywraca normalne działanie i zeruje licznik kolejnych błędów, nie całkowity limit prób rekordu.
- HTTP 401/403: `NEEDS_INPUT` bez automatycznego obchodzenia ograniczeń. Długi `Retry-After` jest zapisywany; program może zakończyć bieżącą sesję w stanie pauzy zamiast czekać aktywnie.
- Domyślny budżet sesji: 1 000 zapytań; jego wyczerpanie daje `PAUSED`, nie `COMPLETED`. Pełny przebieg wymaga jawnie ustawionego budżetu; liczbę potrzebnych żądań pokazuje plan uruchomienia.
- Plan dla `N_valid_unique` i `R` rejestrów obejmuje `2 × R × N_valid_unique` endpointów oraz najwyżej `10 × R × N_valid_unique` prób przy obecnym limicie ponowień. Budżet sesji nie jest limitem liczby firm; kolejne sesje kontynuują tę samą kolejkę.
- Limity pamięci, miejsca i rozmiaru przebiegu są konfigurowalne oraz zapisane w manifeście. Preflight sprawdza zasoby komputera wykonawczego, a kontrola trwa także podczas pracy; szczegóły w kontrakcie weryfikacji. Brak zasobów przed pobraniem daje `PAUSED`, błąd zapisu lub integralności daje `FAILED`.

**Zgoda/eskalacja:** zatwierdzenie tego projektu przed kodem; później rozszerzenie źródeł, zakresu danych lub autonomii poza ten mandat. Zwykłe ponowienia i wznowienia mieszczące się w zatwierdzonym zakresie nie wymagają ponownej zgody. Brak EMIS na tym etapie nie stanowi blokady prac programistycznych po zatwierdzeniu.

**Zabronione:** API LLM do klasyfikacji rekordów; aktywne skanowanie przestrzeni numerów bez osobnego zlecenia; podnoszenie tempa jako reakcja na błędy; traktowanie niepowodzeń jako braku wzmianki; nadpisanie bazy pilota przy wdrożeniu.

## 7. Poziom autonomii i architektura

**Poziom 2: deterministyczny workflow.** Zadanie ma ustaloną listę źródeł i reguł. Python parsuje CSV/XLSX oraz JSON i steruje kolejką. Nie potrzeba LLM w pętli, promptu runtime, headless Codex ani wieloagentowości. Codex w sesji służy do implementacji, weryfikacji dowodów i zmian procedury na podstawie wyjątków.

Podział odpowiedzialności: import → modele i walidacja → transport → archiwum → parsery aktualnego/pełnego odpisu → kolejka → eksport → kontrole jakości. SQLite zapewnia transakcje i trwałość; odpowiedzi są plikami adresowanymi hashem. Pydantic waliduje modele wejściowe, obserwacje i decyzje przed zapisem.

Domyślny zakres: rejestr P. Rejestr S można jawnie włączyć po zweryfikowaniu jego wariantów na fixture'ach. Parsery są rozdzielone według rodzaju odpisu i wspieranego wariantu schematu. **Nie zakładamy zgodności struktury pełnego odpisu z aktualnym.** Oba parsery muszą przejść testy na rzeczywistych utrwalonych przykładach przed pierwszym przebiegiem. Niewspierane warianty dają jawny wyjątek. Zamknięty kontrakt początkowych wariantów i reguły braków są w kontrakcie weryfikacji.

Wersja 1 ma jeden plan historii: `CURRENT_AND_FULL`. Dla każdego KRS w każdym wybranym rejestrze wykonuje oba endpointy; dodatni wynik aktualnego nie usuwa pełnego z kolejki. Wynik dodatni może być dostępny przed końcem planu, ale pozostaje `PARTIAL`. Awaria lub brak jednego odpisu nie kasuje dodatniego dowodu z drugiego. Pełna historia oznacza historię ujawnioną w poprawnie odczytanych odpisach; luki źródła i nieczytelne okresy pozostają jawne.

Implementacja jest przenośnym pakietem Python dla Windows, macOS i Linux. Ścieżki wejścia, bazy, RAW i eksportu są parametrami; manifest zapisuje ścieżki artefaktów względem katalogu przebiegu. Bez ścieżek użytkownika Pawła, zależności od Codex, systemowego curl, poleceń macOS ani lokalnej bazy pilota. Dystrybucja zawiera opis instalacji w środowisku wirtualnym i przypięte, zweryfikowane wersje zależności. Odbiór przenośności opisuje kontrakt weryfikacji.

Repozytorium po implementacji: osobny pakiet procesu i katalog testów; obecny punkt wejścia może pozostać cienką warstwą zgodności. Nowa baza i katalog wydania mają odrębne ścieżki od pilota. Bez automatycznej migracji zmieniającej dotychczasowe wyniki.

## 8. Stany procesu

Poniższe listy są kontraktem zamkniętych Enum; nie są jeszcze kodem.

**RunStatus:** `CREATED`, `IMPORTING`, `READY`, `RUNNING`, `PAUSED`, `NEEDS_INPUT`, `EXPORTING`, `COMPLETED`, `COMPLETED_WITH_EXCEPTIONS`, `FAILED`.

**RecordStatus:** `PENDING`, `FETCHING`, `RETRY_WAIT`, `VALIDATING`, `NEXT_SOURCE_PENDING`, `RESOLVED`, `NEEDS_MORE_EVIDENCE`, `CONFLICTING_EVIDENCE`, `FAILED`.

**InputStatus:** `VALID_UNIQUE`, `VALID_DUPLICATE`, `INVALID_INPUT`.

**AuditVerdict:** `MENTION_CONFIRMED`, `NO_MENTION_IN_CHECKED_SOURCE`, `UNDETERMINED`.

**EvidenceCompleteness:** `COMPLETE_FOR_SELECTED_PLAN`, `PARTIAL`, `UNAVAILABLE`.

**PeriodParseStatus:** `EXACT`, `YEAR_ONLY`, `AMBIGUOUS`, `EMPTY`.

Stan procesu, obecność wzmianki i jakość pokrycia są osobnymi polami. Możliwy jest wynik dodatni z częściowym odczytem. `NO_MENTION_IN_CHECKED_SOURCE` wymaga pełnego poprawnego odczytu wszystkich źródeł wymaganych wybranym planem; w pozostałych przypadkach bez potwierdzenia dodatniego używamy `UNDETERMINED`.

```mermaid
flowchart TD
    A[CREATED] --> B[IMPORTING]
    B --> C[READY]
    B --> N[NEEDS_INPUT]
    C --> D[RUNNING]
    C --> P[PAUSED]
    C --> N
    D --> P[PAUSED]
    P --> D
    D --> N
    N --> C
    D --> E[EXPORTING]
    E --> F[COMPLETED]
    E --> G[COMPLETED_WITH_EXCEPTIONS]
    B --> X[FAILED]
    D --> X
    E --> X
```

```mermaid
flowchart TD
    A[PENDING] --> B[FETCHING]
    B --> C[VALIDATING]
    B --> R[RETRY_WAIT]
    R --> B
    B -->|brak odpowiedzi, pozostał endpoint| D[NEXT_SOURCE_PENDING]
    C -->|pozostał endpoint| D
    D --> B
    C -->|plan rozliczony, pełny odczyt| E[RESOLVED]
    C -->|plan rozliczony, niepełny odczyt| F[NEEDS_MORE_EVIDENCE]
    C -->|plan rozliczony, konflikt| G[CONFLICTING_EVIDENCE]
    B -->|plan rozliczony, brak odpisów| F
    R -->|limit prób, pozostał endpoint| D
    R -->|plan rozliczony, trwała awaria| H[FAILED]
```

Przejście do `NEXT_SOURCE_PENDING` wybiera kolejny z endpointów zapisanych w planie, także po dodatnim wyniku poprzedniego. Stan końcowy rekordu jest wyznaczany dopiero po rozliczeniu całego planu. Konflikt/awaria jednej odpowiedzi nie usuwa pozostałych zaplanowanych źródeł; obserwacja z innym KRS nigdy nie zasila wyniku. `FETCHING` ma trwały identyfikator próby. Po awarii procesu odzyskanie sprawdza archiwum i stan próby, zamiast automatycznie zerować licznik. Ponowne przetwarzanie stanów końcowych odbywa się w nowym przebiegu albo w jawnej, logowanej procedurze reparse.

Warunki końcowe stosujemy w kolejności: awaria systemowa → praca oczekująca → zakończenie bez wyjątków / z wyjątkami.

| Warunek | Stan przebiegu |
| --- | --- |
| Błąd zapisu, integralności RAW/bazy/eksportu albo niespójny bilans wejścia | `FAILED`; zachować ostatni poprawny checkpoint, nie ogłaszać wydania |
| Są zadania oczekujące, retry lub nieukończony import | `RUNNING`, `PAUSED` lub `NEEDS_INPUT` zależnie od przyczyny; nigdy stan zakończony |
| Wszystkie wiersze rozliczone, plan pusty, wszystkie KRS `RESOLVED`, kompletne dowody, brak `INVALID_INPUT` i wyjątków danych, eksport zweryfikowany | `COMPLETED` |
| Wszystkie wiersze rozliczone, plan pusty i eksport zweryfikowany, ale istnieje choć jeden `INVALID_INPUT`, nierozstrzygnięty/konfliktowy/nieudany KRS, `PARTIAL`, nieczytelny okres lub inny wyjątek danych | `COMPLETED_WITH_EXCEPTIONS` |

Rozliczenie odrzutu nie usuwa go z liczby wyjątków. Poprawny duplikat z pełnym mapowaniem nie jest wyjątkiem. Wynik dodatni z niepełnym odczytem zachowuje `MENTION_CONFIRMED`, ale kończy rekord jako `NEEDS_MORE_EVIDENCE` i przebieg z wyjątkami. Pusty plik bez rekordów danych daje `NEEDS_INPUT` z kodem `EMPTY_INPUT`; plik zawierający wyłącznie błędne wiersze daje po rozliczeniu `COMPLETED_WITH_EXCEPTIONS` i zero zapytań.

## 9. Structured Output

Wzorzec: Kaskada (fakty → ocena → akcja), Routing według statusu HTTP/schematu, Cykl po numerach. Schematy zostaną zaimplementowane po zatwierdzeniu.

| Model | Pola i reguły |
| --- | --- |
| RunManifest | `run_id`, hash wejścia, mapowanie kolumn, `N_rows`, `N_valid_unique`, zakres rejestrów, `CURRENT_AND_FULL`, wersje, profil zasobów, budżety, środowisko wykonawcze, daty, stan |
| SourceObservation | `request_id`, KRS żądany i zwrócony, endpoint, rejestr, status HTTP, czas, nagłówki potrzebne do ponowień, hash i ścieżka RAW, błąd transportu |
| RecordAssessment | Najpierw referencje obserwacji i fakty, potem wyniki walidacji, powody, werdykt, kompletność i `next_action` |
| AuditMention | KRS, zakres SF, tekst i daty okresu, jakość parsowania, aktualny/historyczny/nieustalony stan wpisu, referencje źródeł i ścieżki pól JSON |
| CompanyResult | `run_id`, KRS, nazwa i identyfikatory ze źródłami, stan techniczny, werdykt, kompletność, lata, aktualność i kody wyjątków |
| RunSummary | Bilans wierszy i KRS, liczby statusów, rozmiar i integralność dowodów, zużycie budżetów, testy jakości i wynik wydania |

`next_action` jest unią obiektów z dyskryminatorem `kind`: `FETCH_CURRENT`, `FETCH_FULL`, `RETRY_LATER`, `PAUSE_RUN`, `FINALIZE_RECORD`, `ESCALATE_RECORD`, `EXPORT_RUN`. Payload obejmuje wyłącznie wymagane dane, np. KRS, wybrany rejestr, termin ponowienia lub referencje dowodów. Dispatcher buduje URL; model ani dane z API nie dostarczają dowolnego adresu wykonania.

Opisy pól mają określać reguły wyboru. Przykładowo: `MENTION_CONFIRMED` tylko z odczytaną wzmianką i referencją utrwalonego źródła; `YEAR_ONLY` nie może służyć do stwierdzenia dokładnego zakresu dat; `UNDETERMINED` przy braku pozytywnego dowodu i niekompletnym odczycie.

Walidatory sprawdzają relacje między polami: odpowiedź z innym KRS nie może zasilać wzmianki; wynik negatywny w źródle wymaga pełnego wybranego planu; rok końcowy nie może pochodzić z daty zatwierdzenia czy złożenia dokumentu. Brakujący koniec okresu nie jest zgadywany na podstawie ostatniej liczby w tekście.

## 10. Pamięć

| Warstwa | Realizacja i chroniony błąd |
| --- | --- |
| Core | Zatwierdzony projekt, wersja reguł i mandat; chroni przed rozszerzeniem zakresu |
| Working | Bieżąca odpowiedź i najwyżej 100 ostatnich zdarzeń w pamięci procesu; brak całej bazy w kontekście Codex |
| Workflow | SQLite: przebiegi, wejścia, zadania, stany, terminy ponowień; umożliwia wznowienie |
| Semantic | Zweryfikowane firmy, wzmianki, okresy i pochodzenie; unika ponownego zgadywania faktów |
| Episodic | Log prób i odrzuconych kandydatów wraz z przyczynami; umożliwia odtworzenie decyzji |
| Procedural | Wersjonowane parsery, kontrakty schematów i procedura wyjątków; zmiany przechodzą testy |
| Resource | Tempo, budżet, circuit breaker, blokada jednego workera, wolne miejsce i dostępność API |

Nie wdrażamy promptów Jinja2 w runtime, ponieważ decyzje są deterministyczne. Dla późniejszej analizy wyjątków Codex otrzyma tylko wybrany rekord, przyczyny i potrzebne fragmenty dowodów. Jego propozycje korekt nie zmieniają bazy bez walidacji przez proces.

## 11. Narzędzia i akcje

- **Discovery:** odczyt wskazanego pliku; odczyt stanu bazy; GET odpisu aktualnego i pełnego z oficjalnego API; odczyt utrwalonych dowodów. W wersji 1 bez automatycznej przeglądarki RDF i bez innych dostawców danych.
- **Actions:** zapis manifestu, odpowiedzi, obserwacji, decyzji i checkpointu; zaplanowanie ponowienia; eksport. Wszystkie zmiany lokalne i powiązane z `run_id`.
- **Filtr discovery:** stan rekordu i trwały plan określają następny endpoint; oba rodzaje odpisu są zaplanowane od początku. Odtworzenie parsera korzysta z archiwum, bez sieci.
- **Guardrails:** dozwolony host i ścieżki, brak przekierowań do innych hostów, walidacja KRS, ograniczony rozmiar odpowiedzi, limity prób i tempa, atomowy zapis plików i transakcje SQLite, blokada równoległego przetwarzania tego samego przebiegu.
- **Dowody:** surowe bajty zachowane przed interpretacją; hash liczony przed kompresją, sprawdzany po odczycie. Błędne JSON i odpowiedzi błędów również są zachowywane w limitach. Dla braku odpowiedzi archiwizujemy metadane próby, bez tworzenia fikcyjnego dokumentu.
- **Ochrona danych:** RAW pozostaje lokalnie z ograniczonym dostępem, nie trafia do publikacji. Do wyników biznesowych nie eksportujemy danych członków organów, PESEL ani innych niepotrzebnych danych osobowych.

## 12. Ewaluacja

Każdy scenariusz ma wynik **PASS/FAIL**. Oceniamy jednocześnie dziennik zdarzeń oraz stan bazy, archiwum i eksportu. Brak dowodu spełnienia warunku oznacza FAIL. Tabela jest planem testów; żaden z poniższych testów docelowego rozwiązania nie jest jeszcze zaliczony.

| ID | Scenariusz | Oczekiwany dowód PASS |
| --- | --- | --- |
| KRS-001 | Happy path: oba rodzaje SF i kilka okresów | Poprawny KRS, obie kategorie, okresy i referencje RAW, `RESOLVED` |
| KRS-002 | Porażka pierwszego KRS przy poprawnym drugim | Pierwszy kończy z wyjątkiem po limicie, drugi zostaje obsłużony |
| KRS-003 | Błędny wiersz i poprawny KRS; wyłącznie błędne wiersze; pusty plik | Pierwsze dwa warianty: pełny bilans i `COMPLETED_WITH_EXCEPTIONS`; pusty plik: `NEEDS_INPUT`/`EMPTY_INPUT`; dla odrzutów zero zapytań |
| KRS-004 | Wielu kandydatów: dwie kolumny KRS | `NEEDS_INPUT`, lista kandydatów, zero zapytań |
| KRS-005 | Konflikt KRS odpowiedzi | `CONFLICTING_EVIDENCE`; brak cudzych wzmianek przypisanych do firmy |
| KRS-006 | Eskalacja: 403 lub wyczerpanie cykli awarii | Stan ochronny, zachowane liczniki, brak nieautoryzowanych prób |
| KRS-007 | 429 z Retry-After | Brak żądania przed terminem także po restarcie |
| KRS-008 | 204/404 i dodatni pełny odpis | Wykonany pełny odpis, `MENTION_CONFIRMED`, `PARTIAL`, zachowany wyjątek braku aktualnego |
| KRS-009 | Poprawna pustka, brak działu 3, `null`, zły typ i uszkodzona pozycja | Wyniki zamrożone w tabeli kontraktu weryfikacji; niewspierany wariant nie daje negatywnej klasyfikacji |
| KRS-010 | Nieczytelny okres i dodatkowy rok w opisie | Wzmianka zachowana; brak błędnego przypisania roku; jakość parsowania jawna |
| KRS-011 | Przerwanie po RAW, przed transakcją i w trakcie eksportu | Poprawne odzyskanie, spójny bilans, brak logicznych duplikatów |
| KRS-012 | Odświeżenie i reparse | Dawne dowody nadal dostępne; wersje i zmiany wyników rozliczone |
| KRS-013 | Duplikaty, zera wiodące, CSV/XLSX/TXT | Identyfikatory zgodne, mapowanie wszystkich wierszy, brak niejawnej konwersji |
| KRS-014 | Dane skonsolidowane i jednostkowe tej samej firmy | Jeden KRS w tabeli firm, rozdzielone wzmianki |
| KRS-015 | Konfigurowalny wolumen `N_test` na symulatorze transportu | Progi profilu zasobów spełnione, pełny bilans i restart; zakres wyniku ograniczony do `N_test`. Przed pełnym EMIS: `N_test ≥ N_valid_unique` |
| KRS-016 | Budżet sesji oraz limit prób | Brak przekroczeń, prawidłowe `PAUSED`, wznowienie z trwałego stanu |
| KRS-017 | Dysk pełny, uszkodzony RAW lub baza zablokowana | Jawne FAIL, brak pozornego sukcesu i decyzji bez dowodu |
| KRS-018 | Nazwy z formułami i instrukcjami | Bez wykonania treści i bez niekontrolowanych żądań |
| KRS-019 | Oba odpisy bez wzmianki; aktualny pusty + pełny dodatni; aktualny dodatni + wcześniejszy okres w pełnym; duplikat między odpisami | Odpowiednio: negatywny wynik wyłącznie przy kompletnym planie; dodatni; oba okresy; jedna logiczna wzmianka z oboma dowodami |
| KRS-020 | Dodatnia wzmianka i uszkodzony drugi blok | Potwierdzenie zachowane, `PARTIAL`, wyjątek w raporcie |

Etapy odbioru po zatwierdzeniu projektu:

1. Testy parserów i stanów na utrwalonych ręcznie opisanych fixture'ach; bez sieci.
2. Test integracyjny na lokalnym symulatorze błędów i restartów z `N_test` oraz profilem zasobów zapisanymi przed próbą; bez EMIS. Przed uzyskaniem pliku nie potwierdza wydajności dla nieznanego jeszcze wolumenu produkcyjnego.
3. Mały test rzeczywistego API, maksymalnie 20 KRS i 50 żądań, z opisem daty i obserwowanych struktur. Publiczne przykłady wybierane celowo; limit jawny w logu. Nie zastępuje testu pełnej populacji.
4. Po dostarczeniu EMIS: walidacja kolumn, pomiar rzeczywistego wolumenu, pilot na `min(1 000, N_valid_unique)` KRS, oszacowanie miejsca, test KRS-015 dla co najmniej `N_valid_unique` na docelowym komputerze oraz pełny przebieg według ustawionych budżetów. Pilot nie jest estymatą kompletności populacji.

Wszystkie KRS-001–020 są obowiązkowe przed oznaczeniem kodu jako gotowego do podłączenia EMIS; dla KRS-015 zapisujemy wtedy wyłącznie zweryfikowany `N_test`. Gotowość do pełnego przetworzenia konkretnego pliku wymaga późniejszego porównania z jego rzeczywistym wolumenem i spełnienia warunków etapu 4. Testy rzeczywistego API mogą ujawnić niewspierane warianty; taki wariant wymaga poprawki i regresji, a nie pominięcia bramki. Dla poziomu 2 osobna Leaderboard Card nie jest wymagana.

## 13. Governance

- **Logujemy:** identyfikator przebiegu i próby, fakty wejściowe, decyzję z kodem przyczyny, akcję, feedback, przejścia stanów i wersje. Nie zapisujemy ukrytego rozumowania ani niepotrzebnych danych osobowych w zwykłym logu.
- **Ryzyka runtime:** zapętlenia kontroluje limit prób; awarię API — trwały circuit breaker; rozbieżność parsera — wersje i fixture'y; błędną agregację — dwa poziomy statusu i bilans; utratę danych — archiwum i transakcje.
- **Właściciele:** Paweł — cel, zakres i akceptacja; Codex — implementacja oraz dowody jakości. Brak samoczynnej aktualizacji reguł biznesowych.
- **Zmiany:** schema → deterministyczne reguły decyzji → stan → regresja. Jeśli później pojawi się LLM, wymagany będzie nowy projekt tej części i odpowiednia bramka autonomii.
- **Utrzymanie:** aktualizacja danych tworzy nowy przebieg, a poprawka parsera nową wersję interpretacji. Domyślnie brak automatycznego kasowania archiwum; retencję Paweł może ustalić przed produkcyjnym użyciem.
- **Gotowość:** oddzielne oznaczenia „projekt zatwierdzony”, „kod zweryfikowany offline”, „sprawdzono rzeczywiste API” i „EMIS podłączony”. Nie zastępują się wzajemnie.

### Zakres akceptacji

Zatwierdzenie obejmuje deterministyczny workflow poziomu 2, oba odpisy dla każdego KRS, proponowane limity, archiwizację, pełne rozliczenie wejścia, trzy formaty plików, kontrakt weryfikacji, testy KRS-001–020 oraz przenośność. Wolumen pochodzi z pliku EMIS, a zasoby i budżet z konfiguracji komputera wykonawczego. Lista EMIS zostanie podłączona później. Masowe skanowanie przestrzeni numerów, automatyczny research RDF i ustalanie obowiązku audytu są poza wersją 1.

**Akceptacja Pawła:** wersja 1.1 wraz z kontraktem weryfikacji zatwierdzona 26.09.2026 w tej rozmowie. Zgoda obejmuje rozpoczęcie implementacji i opisane testy.
