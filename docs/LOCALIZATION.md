# 다국어 지원

Otter는 10개 언어를 지원합니다. 처음에는 운영체제 언어를 따르고, 지원하지 않는 언어에서는 영어로 표시합니다. 네 앱 모두 설정에서 언어를 직접 고를 수 있습니다.

| 코드 | 설정에 보이는 이름 | Android 폴더 |
| --- | --- | --- |
| `en` | English | `values` |
| `ko` | 한국어 | `values-ko` |
| `ja` | 日本語 | `values-ja` |
| `zh-Hans` | 简体中文 | `values-zh-rCN` |
| `zh-Hant` | 繁體中文 | `values-zh-rTW` |
| `es` | Español | `values-es` |
| `fr` | Français | `values-fr` |
| `de` | Deutsch | `values-de` |
| `pt-BR` | Português (Brasil) | `values-pt-rBR` |
| `ru` | Русский | `values-ru` |

macOS, Windows, Python은 파일 이름에 위 코드를 그대로 씁니다.

## 문자열 위치

| 플랫폼 | 문자열 | 코드에서 쓰는 법 |
| --- | --- | --- |
| Android | `android/app/src/main/res/values*/strings.xml` | `R.string.*` |
| macOS | `apple/Resources/<언어>.lproj/Localizable.strings`, `InfoPlist.strings`. `bundle.sh`가 `.lproj` 폴더를 앱에 복사 | `L("English text")` |
| Windows | `windows/Otter.Sidecar/Strings/Strings.<언어>.xaml` | XAML `{DynamicResource Str.*}`, 코드 `Strings.Get`/`Strings.Format` |
| Python 호스트(Windows·Ubuntu), Ubuntu 앱 | `sidecar_host/otter_sidecar/locales/<언어>.json` | `_("English text")` |

macOS와 Python은 영어 문장 자체를 키로 씁니다. 영어는 번역 표가 필요 없고, 번역이 빠지면 영어가 보입니다.

`locales/*.json`은 패키지에 함께 들어가야 합니다. Ubuntu는 `linux/meson.build`에 파일을 하나씩 적고, Windows는 `Otter.Sidecar.csproj`가 `SidecarRuntime`으로 복사해야 합니다. 파일이 없으면 호스트는 멈추지 않고 영어로 동작합니다.

## 앱에서 언어 고르기

설정의 언어 항목에는 ‘시스템 기본값’과 10개 언어가 있습니다. 언어 이름은 번역하지 않고 그 언어로 표시합니다.

| 플랫폼 | ‘시스템 기본값’이 따르는 언어 | 고른 언어 |
| --- | --- | --- |
| Android | 기기 언어 | AndroidX의 앱별 언어로 저장. Android 13부터는 시스템 설정의 앱 언어와 같음 |
| macOS | macOS의 선호 언어 | 앱 설정(`UserDefaults`)에 저장 |
| Windows | Windows 표시 언어 | 앱 설정에 저장. 표시 중인 언어를 Python 호스트에 `OTTER_LANG`으로 전달 |
| Ubuntu | 아래 환경 변수, OS 로캘 순서 | `~/.config/otter/sidecar.json`의 `language`에 저장(`""`는 시스템 기본값). Otter를 다시 시작하면 모든 화면에 적용 |

Ubuntu에서 `OTTER_LANG`을 설정하면 앱에서 고른 언어보다 우선합니다.

## 로캘 이름 맞추기

Python은 `i18n.py`의 `normalize_language`가 로캘 이름을 지원 언어로 바꿉니다. 대소문자, `_`와 `-`의 차이, `.UTF-8` 같은 인코딩은 무시합니다.

| 로캘 | 언어 |
| --- | --- |
| `zh`, `zh_CN`, `zh_SG`, `zh-Hans*` | `zh-Hans` |
| `zh_TW`, `zh_HK`, `zh_MO`, `zh-Hant*` | `zh-Hant` |
| `pt`, `pt_BR`, `pt_PT` | `pt-BR` |
| 그 밖의 지원 언어(`es_MX`, `fr_CA`, `en_GB` 등) | 지역을 뗀 언어 |
| 지원하지 않는 언어 | `en` |

중국어는 문자 표기가 지역보다 우선합니다. `zh-Hans-HK`는 `zh-Hans`입니다.

`detect_language`는 `OTTER_LANG` → `LC_ALL` → `LC_MESSAGES` → `LANG` → `LANGUAGE`(`:`로 나눈 목록) 순서로 보고, 처음 나오는 지원 언어를 씁니다. `C`와 `POSIX`는 건너뜁니다. 변수에 언어가 하나도 없을 때만 OS 로캘을 봅니다.

## 언어 추가

1. Android: `values-<언어>/strings.xml`, `res/xml/locales_config.xml`, `AppLanguage.kt`
2. macOS: `apple/Resources/<언어>.lproj/Localizable.strings`와 `InfoPlist.strings`, 앱의 언어 목록, `LocalizationTests.swift`, `.github/workflows/apple.yml`
3. Windows: `Strings/Strings.<언어>.xaml`, `Localization/Languages.cs`의 `Languages.All`
4. Python: `locales/<언어>.json`, `i18n.py`의 `LANGUAGE_NAMES`, `linux/meson.build`

## 검사

번역 누락, 쓰이지 않는 번역, 자리표시자(`%@`, `{0}`, `{name}`) 불일치, 코드에 남은 한국어 문장을 테스트가 잡습니다.

| 대상 | 테스트 |
| --- | --- |
| Android | Lint `MissingTranslation`·`StringFormatMatches` |
| macOS | `LocalizationTests` |
| Windows | `sidecar_host/tests/test_i18n.py`의 `WindowsStringsTests`, 스모크 테스트의 키 비교 |
| Python | `sidecar_host/tests/test_i18n.py`, 설치 파일은 `test_linux_camera.py`의 `PackagingTests` |
