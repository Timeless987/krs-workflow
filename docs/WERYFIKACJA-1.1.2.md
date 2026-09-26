# Weryfikacja wydania 1.1.2

Data: 26.09.2026. Wydanie zawiera wszystkie cztery poprawki AUD-I-001–004 opisane w [raporcie 1.1.1](WERYFIKACJA-1.1.1.md), a także poprawkę kodowania konsoli Windows ujawnioną przez GitHub Actions.

## Testy

**37 testów PASS:** wcześniejsze 29, siedem regresji poprawek audytu oraz test konsoli rozpoczynającej pracę z kodowaniem CP1252. [Log](../verification/v1.1.2/unit-tests.log). Oczekiwania testów audytu pozostały zachowane: nieukończony import blokuje eksport, nieznane okresy nie są scalane, częściowy eksport wraca do stabilnego stanu, reparse egzekwuje profil zasobów.

Pierwsza [macierz CI wersji 1.1.1](https://github.com/Timeless987/krs-workflow/actions/runs/36260347375) zaliczyła testy jednostkowe na sześciu kombinacjach systemu i Pythona. Smoke przeszedł na Linux/macOS, lecz na obu Windows zakończył się `UnicodeEncodeError` przy wypisywaniu znaku `Ł` w ścieżce. Wersja 1.1.2 ustawia UTF-8 dla wyjścia i błędów CLI oraz polecenia benchmarku. Nie maskowano błędu zmianą kodowania tylko w konfiguracji CI.

Zainstalowany wheel 1.1.2 sprawdzono poza drzewem źródeł na macOS arm64, Python 3.14.2, z opcją `-I` i konsolą początkowo ustawioną na CP1252. [Smoke dla CSV, TXT, XLSX: PASS](../verification/v1.1.2/smoke-result.json). Test był offline. Rzeczywisty reparse z pomiarem zasobów został wykonany dla 1.1.1; jego kod nie zmienił się w 1.1.2, a scenariusze regresji ponownie przeszły.

**Bieżąca macierz CI:** [GitHub Actions](https://github.com/Timeless987/krs-workflow/actions/workflows/tests.yml). Sprawdza instalację, wszystkie testy i smoke na Windows/macOS/Linux × Python 3.11/3.14. Wynik należy odnosić do konkretnego commita. Na docelowym komputerze użytkownika nadal obowiązuje test instalacji.

## Artefakt i granice

Wheel: `krs_workflow-1.1.2-py3-none-any.whl`. SHA-256: `8a9fe0d2ffd0e39e2e8fac5fb2f72a2a79c91c358b22b44ea8116da5a6b57a5b`. Pliki pakietu porównano z kodem źródłowym; [hashe](../verification/v1.1.2/code-hashes.json). Parser pozostaje w wersji 1.1.1, ponieważ 1.1.2 zmienia wyłącznie obsługę wyjścia konsoli.

Plik EMIS nie został dostarczony i nie wykonano produkcyjnego pobierania. Nie ma limitu 100 tys. rekordów. Po otrzymaniu pliku potrzebne są pilot, oszacowanie miejsca i kwalifikacja rzeczywistego wolumenu na komputerze wykonawczym. Poprzednich wyników 1.1.0 nie przelicza sama instalacja — użyj `reparse`, aby zastosować poprawkę scalania okresów. Raport dokumentuje naprawy i testy, bez deklarowania niezależnego re-audytu.
