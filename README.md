# Wzmianki o badaniu w KRS — workflow 1.1.2

Przenośny proces Python: CSV/TXT/XLSX → pełne rozliczenie wejścia → aktualny i pełny odpis każdego KRS → RAW z hashami → statusy, okresy i wyjątki w CSV/JSON. Wolumen wynika z eksportu EMIS; program nie ma limitu 100 tys. rekordów.

**Zacznij od [instrukcji uruchomienia](INSTRUKCJA.md).**

## Pobranie na inny komputer

Repozytorium jest prywatne. Zaloguj się na GitHub na konto z dostępem, wybierz **Code → Download ZIP** i rozpakuj pliki. Możesz też sklonować repozytorium:

```text
git clone https://github.com/Timeless987/krs-workflow.git
cd krs-workflow
```

Następnie wykonaj instalację i test `smoke` z instrukcji. Plik EMIS wskaż dopiero po udanym teście. Repozytorium zawiera kod i testy; pliki wejściowe, bazy, RAW oraz wyniki pozostają lokalne i są wyłączone z Git przez `.gitignore`.

- [Zatwierdzony projekt 1.1](docs/dokument-projektowy.md)
- [Kontrakt weryfikacji](docs/kontrakt-weryfikacji.md)
- [Poprawki po audycie i wyniki weryfikacji 1.1.2](docs/WERYFIKACJA-1.1.2.md)
- Pakiet: `krs_workflow`; polecenie: `python -m krs_workflow --help`.
- Testy bez sieci: `python -m unittest discover -s tests -v`.
- Test instalacji: `python -m krs_workflow smoke "test instalacji"`.

Instalacja w środowisku wirtualnym:

```text
python -m pip install -r requirements.lock.txt
python -m pip install --no-build-isolation --no-deps .
```

Każdy przebieg ma osobny katalog, bazę, kopię wejścia, archiwum i wydania. Brak wzmianki w KRS nie jest dowodem braku badania. Kod nie ustala obowiązku audytu, treści opinii ani kompletności całej populacji Polski.

Wcześniejszy pilot i pełne dowody lokalnych przebiegów pozostają poza repozytorium. Wersja 1.1.2 usuwa cztery błędy wskazane w audycie implementacji; wcześniejsze dane można ponownie zinterpretować poleceniem `reparse`, zachowując źródłowy przebieg.
