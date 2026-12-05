# Statquest na macOS

## Cel

Pierwsza wersja to instalowalna aplikacja na MacBooka. Pokazuje własną aktywność z GitHuba, Spotify i Apple Health w natywnym interfejsie macOS. Użytkownik może uruchamiać dotychczasowy serwer Statquesta w Dockerze. Wersja na iPhone'a to kolejny etap.

## Wybrana architektura

Natywny interfejs SwiftUI i Swift Charts, własne okno macOS i pakiet `.app`. Osobny klient HTTP korzysta z istniejącego API Statquesta. Domyślne połączenie to `http://127.0.0.1:8080`. Aplikacja pokazuje stan połączenia i sposób uruchomienia serwera, gdy Docker nie działa. Aktualny backend, lokalna baza i konfiguracja integracji pozostają wspólne. Sekrety GitHuba i Spotify zostają w lokalnym `.env` serwera.

Aplikacja internetowa w osobnym oknie byłaby szybsza do opakowania, ale nie dałaby natywnych kontrolek i nawigacji. Przeniesienie całego serwera do aplikacji macOS usunęłoby zależność od Dockera, ale znacząco zwiększyłoby zakres. Wybrany wariant jest aplikacją natywną na Maca z obecnym serwerem.

## Widoki

- **Przegląd** pokazuje ostatnie dane; najpierw liczby i trend, potem aktywność źródła. Każda sekcja ma czas ostatniej synchronizacji i własny stan braku danych lub błędu. Tryb demonstracyjny jest wyraźnie oznaczony. Syntetyczne liczby pochodzą ze źródła `mock`, a karta GitHuba ma stałe dane demonstracyjne. Dane demo nie zastępują danych skonfigurowanego konta.
- **GitHub** pokazuje nazwę, login, awatar, dostępne repozytoria, kalendarz contributions i ostatnie commity oraz pull requesty. Istniejący import zdarzeń działa dalej. Profil i kalendarz pochodzą z GitHub API i nie są wyliczane z zaimportowanych commitów. Dla danych profilu serwer korzysta z uprawnień użytkownika; brak dostępu do danych prywatnych nie blokuje pozostałych sekcji.
- **Spotify** pokazuje ostatnie utwory i wykonawców oraz trend szacowanego czasu słuchania z zaimportowanych odtworzeń. Historia zaczyna się od danych dostępnych podczas synchronizacji.
- **Zdrowie** pokazuje kroki, sen i treningi z danych odebranych przez serwer z iPhone'a. Na pierwszym etapie automatyzacja w Skrótach wysyła dane do istniejącego endpointu. Pierwsza wersja zawiera przepisy na Skróty dla kroków, snu i treningów. Instrukcja wyjaśnia dobór źródła, przypisanie sesji snu do dnia zakończenia i unikanie nakładających się okresów importu ZIP i synchronizacji. Aplikacja macOS pokazuje datę najnowszego pomiaru, żeby było wiadomo, czy synchronizacja działa. Bezpośredni odczyt przez HealthKit należy do późniejszej aplikacji iOS.
- **Ustawienia** pokazują stan trzech integracji i pozwalają ręcznie odświeżyć GitHuba oraz Spotify. Sekcja Apple Health prowadzi do instrukcji wysyłania danych z iPhone'a.

Interfejs używa systemowego panelu bocznego, typografii macOS, SF Symbols, dyskretnych separatorów i wykresów. Obsługuje jasny i ciemny tryb. Nie ma poziomów, XP, buffów, zadań, klas postaci ani stylistyki RPG. Nazwa Statquest jest roboczo zachowana.

## API i prywatność

Przegląd i widoki źródeł korzystają z `/health`, `/connectors`, `/events` oraz istniejącego odświeżania konektorów. Dane do wykresów mają jawny przedział czasu i źródło. Serwer udostępnia agregaty dzienne filtrowane po źródle i stosuje skonfigurowaną strefę czasową oraz reguły przypisania pomiaru do dnia. Ręczna synchronizacja zwraca identyfikator zadania; klient odświeża dane po potwierdzeniu jego zakończenia przez historię synchronizacji. Kalendarz profilu dostaje osobny odczyt na serwerze, by token GitHuba nie trafiał do klienta. Błąd pobrania kalendarza nie wstrzymuje normalnej synchronizacji commitów czy PR-ów. Aplikacja nie pobiera awatara z sieci bezpośrednio bez ustalenia sposobu obsługi tej danej przez serwer.

Docker nadal nasłuchuje lokalnie. Odczyt danych z MacBooka nie wymaga udostępniania całego API w sieci. iPhone korzysta z osobno skonfigurowanego endpointu Apple Health chronionego tokenem, zgodnie z instrukcją bezpieczeństwa repozytorium.

## Odbiór pierwszej wersji

- Pakiet `.app` uruchamia się z Findera oraz łączy z lokalnym serwerem Docker.
- Po zakończonym imporcie aplikacja pokazuje profil i kalendarz GitHuba, ostatnie odsłuchy Spotify i dane zdrowotne za właściwe dni.
- Stan offline, brak konfiguracji oraz brak danych rozróżniane są w interfejsie. Ostatnie udane odświeżenie lub ostatni pomiar są widoczne.
- Weryfikujemy mapowanie danych i błędów na kontrolowanych odpowiedziach oraz pełny przepływ z lokalnym Dockerem w trybie demo. Rzeczywiste konta i pomiary potwierdzamy osobno, jeśli użytkownik podłączy źródła.
- Pierwszy etap obejmuje lokalną dystrybucję macOS. Dystrybucja publiczna i aplikacja iPhone to oddzielne etapy.
