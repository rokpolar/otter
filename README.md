# Otter

Android 태블릿을 USB로 연결해 컴퓨터의 화면을 확장하거나 미러링하는 앱입니다.
컴퓨터에서 Otter를 열어 화면 모드와 해상도를 선택하고, 태블릿에서 터치나 펜으로 조작합니다.

| 플랫폼 | 역할과 실행 방법 |
| --- | --- |
| macOS 14 이상 | 화면 공유 호스트. 아래 명령으로 앱을 빌드해 엽니다. |
| Android 10 이상 | 태블릿 수신기. APK를 설치하고 Otter를 엽니다. |
| Windows 10/11 | WPF 호스트. Windows에서 .NET 8로 빌드합니다. |
| Ubuntu 24.04 | GTK 호스트. Meson으로 설치한 뒤 앱 목록에서 Otter를 엽니다. |

## Mac과 Android 연결

Mac에 Swift 도구와 Android SDK Platform Tools를 설치합니다. 태블릿에서 USB 디버깅을 켠 뒤 데이터 전송을 지원하는 케이블로 연결하고 이 Mac을 허용합니다.

```bash
bash apple/scripts/bundle.sh
open apple/.build/Otter.app
```

태블릿 앱을 소스에서 설치하려면 JDK 17과 Android SDK 36을 준비합니다.

```bash
cd android
./gradlew :app:installDebug
```

태블릿에서 Otter를 열고 Mac에서 화면 기록을 허용합니다. 터치와 펜 입력에는 손쉬운 사용 권한이 필요합니다.
확장 모드에서는 Mac 앱의 화면 배치도에서 태블릿을 드래그할 수 있습니다.
PDF에 필기하려면 PDF 창을 태블릿으로 옮기고 해당 앱에서 펜 도구를 선택하세요.

Windows와 Ubuntu의 확장 화면 드라이버, 캡처 도구와 설치 절차는 [플랫폼별 호스트 안내](docs/SIDECAR-HOSTS.md)를 참고하세요.
