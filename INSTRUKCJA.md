# KRS workflow 1.1.2 — uruchomienie na innym komputerze

Program przetwarza wskazany plik CSV, TXT lub XLSX. Liczba rekordów wynika z pliku; nie ma limitu 100 tys. Dla każdego poprawnego unikalnego KRS pobiera odpis aktualny i pełny z rejestru przedsiębiorców P. Zwraca wzmianki o złożeniu dokumentu badania, okresy, pełne statusy wejścia i wyjątki.

## Instalacja

Pobierz prywatne repozytorium `Timeless987/krs-workflow` przez **Code → Download ZIP** po zalogowaniu na GitHub albo przez `git clone`. Rozpakuj paczkę w wybranym katalogu. Potrzebny jest Python 3.11 lub nowszy oraz połączenie z internetem do instalacji zależności i późniejszego pobierania KRS. Kod ma działać na Windows, macOS i Linux. Faktyczny zakres wykonanych testów podaje `docs/WERYFIKACJA-1.1.2.md`; bieżące wyniki CI są w zakładce **Actions** repozytorium.

Utwórz środowisko wirtualne:

```text
python -m venv .venv
```

Aktywacja na Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Aktywacja na macOS/Linux:

```sh
source .venv/bin/activate
```

Na macOS/Linux przed aktywacją polecenie może nazywać się `python3`. Następne komendy wykonuj w aktywnym środowisku, z katalogu paczki:

```text
python -m pip install -r requirements.lock.txt
python -m pip install --no-build-isolation --no-deps .
python -m krs_workflow smoke "test instalacji"
```

Smoke test jest bez sieci: sprawdza CSV, TXT, XLSX, wznowienie i eksport w katalogach ze spacjami i znakami Unicode. Powinien pokazać PASS dla trzech formatów. Katalog testu musi być nowy. Nie przenoś środowiska `.venv` między komputerami — instalację wykonaj na komputerze docelowym.

## Nowy przebieg

Przykład CSV z kolumną `KRS`:

```text
python -m krs_workflow init "firmy.csv" "przebiegi/emis-01" --disk-budget-mib 4096
python -m krs_workflow plan "przebiegi/emis-01"
```

`4096` oznacza przykładowy budżet 4 GiB na ten przebieg, a nie wymaganie stałe. Dobierz go do miejsca na komputerze i prognozy po pilocie. Domyślna rezerwa wolnego miejsca wynosi 2 GiB; domyślny limit pamięci programu 1 GiB. Opcje `--disk-reserve-mib` i `--max-rss-mib` ustawiasz podczas `init`. Parametry zostają zapisane w manifeście. Rozmiar źródła oraz RAW, bazy i eksportu wchodzi do budżetu przebiegu.

Dla XLSX wskaż kartę i kolumnę, gdy wybór jest niejednoznaczny:

```text
python -m krs_workflow init "firmy.xlsx" "przebiegi/emis-01" --disk-budget-mib 4096 --sheet "Firmy" --column "KRS" --header-row 1
```

Można podać `--column-index 3` zamiast nazwy. Kolumny są numerowane od 1. CSV/TXT powinny być w UTF-8; separator CSV jest rozpoznawany lub ustawiany przez `--delimiter ";"`. Formułę w komórce KRS trzeba wcześniej zastąpić wartością. Błędne wiersze pozostają w rozliczeniu.

Jeżeli `init` zwróci `NEEDS_INPUT` z listą kart/kolumn, popraw wybór bez pobierania danych:

```text
python -m krs_workflow import "przebiegi/emis-01" --sheet "Firmy" --column "KRS"
```

## Pobieranie i wznowienie

```text
python -m krs_workflow run "przebiegi/emis-01" --budget 1000 --wait
python -m krs_workflow status "przebiegi/emis-01"
```

Budżet dotyczy żądań w jednej sesji, a nie rekordów. Standardowy plan obejmuje dwa żądania na KRS, zanim uwzględni ponowienia. Następne uruchomienie tej samej komendy kontynuuje kolejkę. `--wait` pozwala czekać na terminy retry i pauzy API. Bez tej opcji program zapisuje pauzę i kończy sesję; termin jest widoczny w statusie. `Ctrl+C` zachowuje postęp, a następna sesja rozlicza przerwaną próbę. Czas pobierania zależy od liczby firm i opóźnień API, przy maksymalnie jednym rozpoczętym żądaniu na sekundę.

`NEEDS_INPUT` po HTTP 401/403 wymaga wyjaśnienia przyczyny dostępu. Po jej usunięciu użyj `--continue-after-input`; próby nadal podlegają limitowi. Po wyczerpaniu trzech cykli odzyskania dostępności API konieczny jest nowy przebieg po usunięciu przyczyny. Nie zwiększaj tempa w odpowiedzi na błędy.

Po rzeczywistym błędzie zapisu `FAILED`, usuń przyczynę, a następnie:

```text
python -m krs_workflow recover "przebiegi/emis-01"
```

Odzyskanie sprawdza wejście, bazę i hashe RAW. Uszkodzonych dowodów nie zatwierdza. Przy nieukończonym imporcie ponów `import`; jeżeli nie udało się nawet zapisać kopii wejścia, utwórz nowy katalog przebiegu.

## Wyniki

```text
python -m krs_workflow export "przebiegi/emis-01"
python -m krs_workflow export "przebiegi/emis-01" --year 2024
```

Program wypisuje ścieżkę katalogu wydania. Zawiera on CSV i JSON: `wejscie_statusy`, `firmy_statusy`, `firmy_z_opinia`, `opinie_okresy`, `wyjatki` oraz podsumowanie. Filtr roku obejmuje okresy i dodatni podzbiór; pełne statusy zawsze rozliczają całe wejście. Eksport podczas pauzy jest częściowy i nie zmienia przebiegu w ukończony. Powtórny identyczny eksport zwraca to samo sprawdzone wydanie.

W Excelu importuj identyfikatory jako tekst, aby zachować zera wiodące. CSV ma UTF-8 z BOM i separator średnik. Tekst zaczynający się od znaku formuły jest neutralizowany apostrofem. JSON zachowuje typy i oryginalne wartości. Odwołania do dowodów prowadzą do plików `receipts` i RAW w katalogu przebiegu; tam są daty pobrania i adresy źródeł.

- `COMPLETED`: pełne rozliczenie bez wyjątków.
- `COMPLETED_WITH_EXCEPTIONS`: rozliczone wejście i zakończony plan, lecz są odrzuty, nierozstrzygnięcia lub problemy danych.
- `PAUSED`/`NEEDS_INPUT`: pozostała praca lub wymagana decyzja.
- `FAILED`: awaria systemowa albo integralności, bez poprawnego zakończenia.

Brak wzmianki nie dowodzi, że badania nie było. Data pobrania nie jest datą badania. Brak odpisu aktualnego nie usuwa potwierdzonej historycznej wzmianki z pełnego.

## Reparse i odświeżenie

Ponowna interpretacja zachowanych źródeł bez sieci:

```text
python -m krs_workflow reparse "przebiegi/emis-01" "przebiegi/emis-reparse-01"
python -m krs_workflow export "przebiegi/emis-reparse-01"
```

Reparse tworzy osobną kopię przebiegu i wymaga miejsca na nią. Nowe pobranie aktualnych danych to nowy `init` z tym samym plikiem i innym katalogiem. Poprzednie wydania i dowody pozostają dostępne.

Przed kopiowaniem reparse sprawdza docelowy dysk i profil zasobów zapisany w przebiegu. Kontrola działa także podczas kopiowania i interpretacji. Wynik pojawia się pod docelową nazwą dopiero po zakończeniu; obsłużony błąd usuwa wyłącznie niedokończoną kopię roboczą. `PAUSED` oznacza brak zasobów, `NEEDS_INPUT` — brak możliwości ich pomiaru. Po usunięciu przyczyny ponów `reparse`; źródło pozostaje zachowane. Nagłe wyłączenie komputera może pozostawić obok celu katalog `.reparse-*`, który można usunąć po upewnieniu się, że proces już nie działa.

Po aktualizacji z 1.1.0 ponownie zinterpretuj wcześniejsze RAW, aby poprawka scalania nieznanych okresów objęła także już zapisane wyniki. Samo zainstalowanie nowej wersji nie przelicza historycznych ocen. Nieukończony import wymaga poprawienia wyboru kolumny/karty przed eksportem.

## Sprawdzenie większego pliku

Najpierw rozlicz import, wykonaj pilot i sprawdź `plan`, a następnie uruchom test na docelowym komputerze:

```text
python -m krs_workflow.benchmark --records 1000 --output "test skali 01" --disk-budget-mib 4096
```

Wartość `--records` jest parametrem testu. Przed pełnym EMIS dobierz ją co najmniej do liczby unikalnych KRS i rozszerz fixture'y o rozmiary oraz strukturę wynikające z pilota. Domyślny symulator ma małe odpowiedzi i sprawdza kolejkę, bilans i restart; sam nie dowodzi obsługi dowolnie dużych dokumentów. Wynik zapisuje liczbę rekordów, pamięć, dysk, czas i środowisko. Nie oznaczaj nieprzetestowanego wolumenu jako zweryfikowany.
