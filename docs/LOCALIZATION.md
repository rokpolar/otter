# 다국어 지원

Otter는 영어와 한국어를 지원합니다. 앱은 운영체제 언어를 따르고, 지원하지 않는 언어에서는 영어로 표시합니다.

## 문자열 위치

| 플랫폼 | 문자열 | 코드에서 쓰는 법 | 언어 선택 |
| --- | --- | --- | --- |
| Android | `android/app/src/main/res/values/strings.xml`(영어), `values-ko/strings.xml` | `R.string.*` | 기기 언어 |
| macOS | `apple/Resources/<언어>.lproj/Localizable.strings`, `InfoPlist.strings` | `L("English text")` | macOS 언어. `bundle.sh`가 `.lproj` 폴더를 앱에 복사 |
| Windows | `windows/Otter.Features.Sidecar/Strings/Strings.<언어>.xaml` | XAML `{DynamicResource Str.*}`, 코드 `Strings.Get`/`Strings.Format` | Windows 표시 언어. Python 호스트에 `OTTER_LANG`으로 전달 |
| Python 호스트(Windows·Ubuntu), Ubuntu 앱 | `sidecar_host/otter_sidecar/i18n.py` | `_("English text")` | `OTTER_LANG` → `LC_ALL`/`LC_MESSAGES`/`LANG` → OS 로캘 |

macOS와 Python은 영어 문장 자체를 키로 씁니다. 영어는 번역 표가 필요 없고, 번역이 빠지면 영어가 보입니다.

## 언어 추가

1. Android: `values-<언어>/strings.xml`
2. macOS: `apple/Resources/<언어>.lproj/Localizable.strings`와 `InfoPlist.strings`
3. Windows: `Strings/Strings.<언어>.xaml`, 그리고 `Strings.cs`의 `Supported`에 언어 코드
4. Python: `i18n.py`의 `CATALOGS`에 사전 추가

## 검사

번역 누락, 쓰이지 않는 번역, 자리표시자(`%@`, `{0}`, `{name}`) 불일치, 코드에 남은 한국어 문장을 테스트가 잡습니다.

| 대상 | 테스트 |
| --- | --- |
| Android | Lint `MissingTranslation`·`StringFormatMatches` |
| macOS | `LocalizationTests` |
| Windows | `sidecar_host/tests/test_i18n.py`의 `WindowsStringsTests`, 스모크 테스트의 키 비교 |
| Python | `sidecar_host/tests/test_i18n.py` |
