# Google Play 출시 준비 체크리스트

**이 문서는 Google Play 정책 준수를 보증하지 않습니다.** Play Console 제출과 정책 확인은 아직 하지 않았습니다.
표기: ✅ 저장소에서 확인 · ⚠️ 조치 필요 · ❓ 확인 필요(코드만으로 판단 불가)

## 빌드·서명

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| applicationId | ✅ | `com.rokpolar.otter`. 첫 업로드 후 변경 불가. 이전 `com.rokpolar.myapp` 설치본과는 별개 앱이므로 기존 테스트 기기는 새로 설치 |
| versionCode / versionName | ✅ | 2 / 1.1.0. 업로드마다 versionCode 증가 필요 |
| Android App Bundle | ✅ | `./gradlew :app:bundleRelease`, CI에서도 생성 |
| 업로드 키 서명 | ✅ | `android/secrets.properties`(git 제외) 또는 `OTTER_UPLOAD_*` 환경변수. 없으면 미서명 AAB. `-PrequireReleaseSigning=true`이면 키가 없을 때 빌드 실패. 임시 키로 서명 경로 확인함 |
| CI 서명 AAB | ⚠️ | Actions에서 `android` 워크플로를 수동 실행하고 `signed`를 켜면 서명 후 `jarsigner`로 검증한 AAB를 산출물로 올림. 저장소 Secrets 4개 등록 필요(아래) |
| Play 앱 서명 | ❓ | Play Console에서 등록 필요 |
| targetSdk / compileSdk | ✅ | 36 / 36, minSdk 29. 제출 시점의 Play 대상 API 요건 재확인 필요 |
| 코드 축소(R8) | ✅ | 꺼져 있음. 의존성이 적어 필수는 아님 |
| Lint | ✅ | 오류 0, 경고 0. 의도적으로 끈 항목은 `android/app/lint.xml`에 사유와 함께 기록 |

`android/secrets.properties` 형식:

```properties
storeFile=/절대/경로/upload.jks
storePassword=...
keyAlias=upload
keyPassword=...
```

CI 서명에 필요한 저장소 Secrets:

| 이름 | 값 |
| --- | --- |
| `OTTER_UPLOAD_STORE_BASE64` | 키스토어 파일의 base64(`base64 -i upload.jks`) |
| `OTTER_UPLOAD_STORE_PASSWORD` | 키스토어 비밀번호 |
| `OTTER_UPLOAD_KEY_ALIAS` | 키 별칭 |
| `OTTER_UPLOAD_KEY_PASSWORD` | 키 비밀번호 |

## 권한·컴포넌트

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 권한 | ✅ | `INTERNET`만 사용. 용도는 ADB 포워딩을 위한 `127.0.0.1` 루프백 소켓. 외부 서버 접속 코드 없음 |
| 내보낸 컴포넌트 | ✅ | `MainActivity`(런처·USB 액세서리 인텐트)만 exported. `SettingsActivity`는 비공개 |
| 소켓 노출 | ✅ | `127.0.0.1`에만 바인드하고 루프백이 아닌 연결은 거부 |
| USB 사용자 동의 | ✅ | AOA는 Android 시스템 액세서리 대화상자, ADB는 USB 디버깅 승인 대화상자 사용 |
| AOA 식별 문자열 | ✅ | 설명 `Otter USB Display`, URI 없음(이번 수정) |
| 백업 | ✅ | `allowBackup=false`(API 29–30)와 모든 항목을 제외한 `dataExtractionRules`(API 31+). 설정은 기기 밖으로 나가지 않음 |
| 자격 증명 저장 | ✅ | 저장하는 자격 증명 없음 |

## 정책·스토어 등록 정보

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 개인정보처리방침 URL | ⚠️ | 없음. Play 등록에 필요 |
| Data Safety | ❓ | 코드상 수집·전송하는 개인 데이터 없음(분석·광고·충돌 보고 SDK 없음). 선언 전 최종 빌드의 의존성 재확인 |
| 라이선스 | ⚠️ | 저장소 LICENSE 없음. AndroidX·Material(Apache-2.0) 고지 화면 없음 |
| 최소 기능 | ⚠️ | 데스크톱 호스트 없이는 대기 화면만 표시. 호스트가 필요한 앱임을 스토어 설명에 명시하고 심사자용 안내와 시연 영상 준비 필요 |
| 심사자 안내 | ⚠️ | 아래 초안을 Play Console "앱 액세스" 설명에 사용 |

## 태블릿·대화면

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 방향·세로 모드 | ✅ | 가로 고정(`screenOrientation="landscape"`) 제거. 대기 중 자유 회전, 연결 시 방향 고정(`SCREEN_ORIENTATION_LOCKED`). Mac 실기(태블릿 TB710FU, 스마트폰 Galaxy A17) 확인 완료 |
| 다중 창·크기 변경 | ❓ | `configChanges`에 `orientation|screenSize|smallestScreenSize|screenLayout|keyboardHidden` 적용 완료. 분할 화면·자유 창 크기 변경 실기 확인 필요 |
| 스타일러스 | ✅ | 필압·기울기·호버·지우개 전송, 로컬 잉크 미리보기 |
| 키보드·마우스 | ❓ | 태블릿에 연결한 외부 입력 장치 동작 미확인 |

## 안정성·진단

| 항목 | 상태 | 내용 |
| --- | --- | --- |
| 충돌 보고 | ❓ | 외부 충돌 보고 SDK 없음(로컬 우선 원칙과 일치). Play Console의 Android vitals에 의존 |
| 진단 | ✅ | Android 설정 화면에서 최근 연결 기록(200줄) 공유 시트로 내보내기, 데스크톱 호스트 진단 복사 지원(외부 자동 전송 없음) |

## 심사자 안내 초안

> Otter는 Android 태블릿을 컴퓨터의 USB 보조 디스플레이로 사용합니다. 계정이나 인터넷 연결이 필요 없습니다.
> 1. macOS 14 이상 컴퓨터에 Otter 호스트를 설치합니다(설치 링크: 출시 전 기입).
> 2. 데이터 전송을 지원하는 USB 케이블로 태블릿을 연결합니다.
> 3. 컴퓨터의 Otter에서 연결 방식을 AOA로 선택하면 USB 디버깅 없이 Android가 액세서리 연결 허용을 묻습니다. 허용하면 Otter가 열리고 화면이 표시됩니다.
> 4. 호스트가 없으면 앱은 연결 대기 화면과 설정만 표시합니다. 시연 영상: 출시 전 기입.

## 데스크톱 호스트 배포

| 플랫폼 | 상태 | 내용 |
| --- | --- | --- |
| macOS | ⚠️ | 임시 서명 번들. Play 심사자용 설치 링크·일반 배포에는 Developer ID 서명·공증 DMG 필요(v1.0 P0). 비공개 CGVirtualDisplay API 사용으로 Mac App Store 불가 |
| Windows | ⚠️ | Python·FFmpeg·adb 별도 설치 필요. 설치 프로그램·서명 없음 |
| Ubuntu | ✅ | `.deb` 패키지 생성(CI) |
