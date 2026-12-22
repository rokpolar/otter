# 저장소 감사 보고서 (2026-12-01)

대상: `main` 467da1f "feat. Launch Otter as a standalone USB display app" 및
작업 브랜치 `fix/protocol-compat-and-release-readiness`.
표기: **[확인]** 코드·명령으로 직접 확인, **[추정]** 코드 근거는 있으나 실기 미확인, **[제안]** 개선 제안.

## 1. 제품 범위

Otter는 USB 사이드카(보조 디스플레이) 전용 앱입니다. 생산성 기능(할 일·노트·캘린더·동기화 서버)은
별도 앱으로 분리됐으며 이 감사의 범위가 아닙니다. 저장소에도 해당 코드는 없습니다. [확인]
분리 과정에서 남은 흔적(`.gitignore`의 `server/` 항목, `SIDECAR-HOSTS.md`의 할 일·동기화 언급)은 이번에 정리했습니다.

## 2. 구성

| 경로 | 역할 | 언어·스택 | 규모 |
| --- | --- | --- | --- |
| `android/` | 태블릿 수신기(유일한 클라이언트) | Kotlin, MediaCodec, View 시스템 | 소스 14개, 테스트 4개 |
| `apple/` | macOS 호스트 | Swift/SwiftUI, ScreenCaptureKit, VideoToolbox, IOKit(C), 비공개 CGVirtualDisplay(ObjC) | 소스 17개, 테스트 3개(+1) |
| `sidecar_host/` | Windows·Ubuntu 공통 호스트 엔진 | Python 3.10+, GStreamer/FFmpeg, D-Bus, XTest, Win32 ctypes | 모듈 15개, 테스트 7개 |
| `windows/` | Windows 셸 | WPF(.NET 8), Python 엔진을 NDJSON stdin/stdout으로 구동 | 프로젝트 3개 |
| `linux/` | Ubuntu 셸 | GTK4/libadwaita(PyGObject), Meson, .deb | 모듈 5개 |
| `.github/workflows/` | CI | Android·Apple·Ubuntu·Windows 각각 | 4개 |

## 3. 기준선(Baseline) — 이번 감사에서 실행한 결과

| 항목 | 결과 | 환경 |
| --- | --- | --- |
| Android `testDebugUnitTest` | 15/15 통과 (변경 후 16/16) [확인] | 이 Mac, Android Studio JBR 17 |
| Android `assembleDebug`, `bundleRelease` | 성공 [확인] | 〃 |
| Android `lintDebug` | 오류 0, 경고 24 [확인] | 〃 |
| Python 호스트 테스트 | 23개 중 16 통과, 7 건너뜀(GStreamer/GNOME/X11 필요) [확인] | macOS, Python 3.13 |
| Swift `swift build -c release` | 성공 [확인] | Command Line Tools |
| Swift `swift test` | **실행 불가** — CLT에 XCTest 없음 [확인]. CI(macos-26)에서만 실행 | |
| Windows `dotnet build` | 미실행 — WPF는 Windows 필요 | |
| 실기(태블릿) | 미실행 — `adb devices`에 기기 없음 [확인] | |

성능 기준선은 기존 실기 기록만 있습니다. [BENCHMARKS.md](BENCHMARKS.md)를 참고하세요.

## 4. 발견 사항

### P0 — 안정성·보안·핵심 호환성

| # | 내용 | 근거 | 상태 |
| --- | --- | --- | --- |
| A1 | macOS `readPacket`이 알 수 없는 패킷 type에서 예외 → 터치 리더 종료 → 세션 끊김. Android·Python은 무시. 어떤 확장 패킷도 Mac 연결을 끊는 구조 | `Protocol.swift` 기존 211행, `StreamSession.swift` 427행 | **수정**: 건너뛰도록 변경, 3개 플랫폼 테스트 추가 |
| A2 | macOS ADB가 `adb devices` 출력에 `\tdevice`가 있는지만 확인하고 `-s` 없이 `forward`. 기기 2대·에뮬레이터·네트워크 adb 대상이 있으면 실패하거나 다른 기기로 연결될 수 있음. Python 호스트는 이미 USB 기기 1대만 선택 | `AdbTransport.swift` | **수정**: `AdbDeviceList`로 같은 규칙 적용, 모든 adb 호출에 `-s` |
| A3 | AOA 핸드셰이크가 URI로 `https://github.com/submonitor`(이 프로젝트 소유가 아닌 계정으로 보임)를 보냄. 앱 미설치 시 Android가 이 주소를 사용자에게 제시 | `aoa_usb.c` 197행 | **수정**: URI 비움, 설명을 `Otter USB Display`로. 필터 일치 필드는 유지 |
| A4 | Android 릴리스 서명·AAB 구성 없음. CI는 미서명 APK만 생성 | `build.gradle.kts` | **수정**: `secrets.properties`/환경변수 기반 선택 서명, CI에 `bundleRelease` 추가 |
| A5 | `targetSdk 36` + `screenOrientation="landscape"`. Android 16의 큰 화면(sw≥600dp)에서는 방향·크기 제한이 무시됨. HELLO는 항상 가로 해상도를 보내므로 세로 사용 시 레터박스·재연결 가능 | `AndroidManifest.xml`, `AppSettings.resolveResolution` | 수정됨 — 가로 고정 제거, 연결 시 방향 고정(#35), HELLO는 앱 창 크기. TB710FU·Galaxy A17 실기 확인 |
| A6 | `applicationId`가 `com.rokpolar.myapp`이었음. 첫 Play 업로드 후 바꿀 수 없음 | `build.gradle.kts` | **변경**: `com.rokpolar.otter`(제품 이름 전체를 Otter로 변경) |
| A7 | 저장소에 LICENSE 파일 없음 | 루트 | 해결: MIT `LICENSE` 추가(2026-12-04) |
| A8 | macOS 확장 디스플레이는 비공개 CGVirtualDisplay API 사용. Mac App Store 배포 불가, OS 업데이트로 깨질 수 있음 | `virtual_display.m`, `SIDECAR-TEST.md` | 완화: 가상 디스플레이를 만들지 못하면 그 연결은 미러링으로 표시(API 없음은 즉시, 생성 실패는 5초 후) |

### P1 — 일관성·통합

| # | 내용 |
| --- | --- |
| B1 | 프로토콜이 Swift·Kotlin·Python 3곳에 중복 구현됐고 공유 테스트 벡터가 없음. HELLO 범위 검증도 다름(Python 640–3840×640–2400 거부, Swift는 클램프, Kotlin은 1–8192) → **수정**: `protocol/vectors/v1.json`을 세 구현이 공유. HELLO는 1–8192만 수락하고 호스트가 macOS와 같은 규칙으로 맞춤([PROTOCOL.md](PROTOCOL.md)) |
| B2 | 능력 교환(capability negotiation) 패킷이 없음. 호스트가 태블릿이 지원하는 기능을, 태블릿이 호스트 OS의 지원 범위(필압, 확장 가능 여부)를 알 수 없음 → **일부 수정**: 호스트 → 태블릿 CAPS 추가([PROTOCOL.md](PROTOCOL.md)). 태블릿 → 호스트 방향은 필요해질 때 추가 |
| B3 | 이름 불일치: "MyApp"이 패키지·경로·안내 문구에 섞여 있었음 → **모두 Otter로 변경**. "SubMonitor"는 내부 이름과 AOA 식별자(태블릿 필터 호환)로 남아 있음 |
| B4 | macOS 오류 문구 일부 영어(`TransportError` 등). 이번에 ADB 관련 문구만 한국어로 맞춤 |
| B5 | 설정이 플랫폼마다 따로 저장(Mac UserDefaults, Windows `%APPDATA%/Otter`, Ubuntu `~/.config/otter`, Android SharedPreferences `submonitor_settings`). 공통 스키마·프로필 없음 |
| B6 | macOS는 고정 호스트 포트 27183, Python 호스트는 `tcp:0` 동적 포트. 다른 프로그램이 27183을 쓰면 Mac만 실패 [추정] → **수정**: macOS도 `tcp:0` 사용(`AdbTransportForwardTests`) |

### P2 — 성능·자동화

| # | 내용 |
| --- | --- |
| C1 | Windows·Ubuntu 인코딩은 소프트웨어(libx264/x264enc)만 사용. 하드웨어 인코더(Media Foundation, VA-API, NVENC) 경로 없음 |
| C2 | 적응형 비트레이트 없음. 비트레이트는 고정 프리셋(8/18/30 Mbps) |
| C3 | 로컬 커서 렌더링 없음. 모든 호스트가 커서를 영상에 합성(`showsCursor = true`, `-draw_mouse`, `cursor-mode`, `show-pointer=true`) [확인] |
| C4 | 성능 측정이 수동 로그 기반. 자동 벤치마크 하네스 없음 |
| C5 | Windows·Ubuntu는 AOA 미지원(ADB 전용 → USB 디버깅 필수) |
| C6 | Windows 호스트는 Python·FFmpeg·adb를 사용자가 별도 설치해야 함. 비전문가 온보딩 장벽 |

### 문서와 구현의 차이

| 문서 | 차이 | 조치 |
| --- | --- | --- |
| `SIDECAR-TEST.md` 절차 | `apple/.build/Otter.app`을 엶 → 실제 번들은 `Otter.app` | 이번에 수정 |
| `SIDECAR-TEST.md` 10월 기록 | `:feature-sidecar` 모듈은 현재 없음(`:app`) | 과거 기록이므로 유지, 주석 추가 |
| `SIDECAR-HOSTS.md` | "동기화 서버 토큰·할 일 설정" 언급 → 분리된 앱의 기능 | 문구 정리 |
| README | 사이드카 기능만 설명 → 구현과 일치 | — |

### 중복·불필요 의존성

- 불필요한 외부 의존성은 발견하지 못했습니다. Android는 AndroidX core/appcompat/material/motionprediction만 사용합니다. [확인]
- Python 호스트는 표준 라이브러리 + 시스템 GStreamer/FFmpeg만 사용합니다. [확인]
- 중복은 프로토콜 3중 구현(언어가 달라 불가피)과 플랫폼별 설정 저장소입니다.

## 5. 이번 변경으로 남은 한계

- macOS 변경(A1, A2)은 로컬에서 `swift build` 성공과 임시 실행 파일 검증만 했습니다. XCTest는 CI에서 실행됩니다.
- 실기 태블릿·Windows·Ubuntu 그래픽 세션에서 재확인하지 않았습니다.
- A5~A8은 사용자 결정 또는 실기 확인이 필요합니다.

## 6. 이름 변경(MyApp → Otter)

패키지·경로·식별자·안내 문구의 `MyApp`/`myapp`/`MYAPP`를 모두 `Otter`/`otter`/`OTTER`로 바꿨습니다.

| 바뀐 것 | 이전 → 이후 | 기존 사용자 영향 |
| --- | --- | --- |
| Android applicationId·패키지 | `com.rokpolar.myapp` → `com.rokpolar.otter` | 별개 앱으로 설치됨. 이전 앱의 태블릿 설정은 넘어오지 않음(다른 앱의 저장소는 읽을 수 없음) |
| macOS 번들 ID·URL 스킴 | `com.rokpolar.myapp`, `myapp://` → `com.rokpolar.otter`, `otter://` | 설정은 첫 실행 때 이전 도메인에서 복사. **화면 기록·손쉬운 사용 권한은 다시 허용해야 함** |
| macOS 로컬 서명 인증서 | `MyApp Local Development` → `Otter Local Development` | 이전 인증서가 있으면 그대로 쓰고, 없으면 `setup-local-signing.sh`가 새로 만듦 |
| Windows 설정 | `%APPDATA%/MyApp/sidecar.json` → `%APPDATA%/Otter/sidecar.json` | 새 파일이 없으면 이전 파일을 읽음 |
| Ubuntu 설정·명령·패키지 | `~/.config/myapp`, `myapp`, `myapp.desktop` → `otter` | 설정은 이전 파일을 읽음. 이전 .deb는 따로 제거 |
| Python 패키지 | `myapp_sidecar` → `otter_sidecar` | |
| 환경변수 | `MYAPP_PYTHON`·`MYAPP_ADB`·`MYAPP_FFMPEG`·`MYAPP_APKSIGNER` → `OTTER_*` | 이전 이름은 더 이상 읽지 않음 |

이전 설정 경로를 읽는 코드에는 호환을 위해 `MyApp`/`myapp` 문자열이 의도적으로 남아 있습니다.
