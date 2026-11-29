# TOPST ETS2 Data Collector

Windows PC1에서 사람이 ETS2를 수동 운전할 때, 게임이 적용한 조향과 차량 속도를 읽어 D3-G로 보냅니다. D3-G가 이 값을 AI-G 카메라 프레임과 맞춰 학습용 CSV와 JPEG를 저장합니다. PC1에서도 송신 기록을 JSONL로 확인할 수 있습니다.

```text
수동 운전자 → ETS2 → Funbit Telemetry → PC1 Data Collector ── UDP 10020 ──┐
                           (선택) 실제 게임패드 조향 → PC1                ├→ D3-G → 학습 JPEG + label.csv
                               AI-G 카메라 → 영상 수집기 ── TCP 10010 ────┘
```

## 처음 설치하는 팀원

1. 비공개 GitHub 저장소에 로그인하고 팀 초대를 수락합니다. **Code → Download ZIP**으로 받은 파일을 압축 해제합니다. Git 사용자는 **Code → HTTPS**에서 URL을 복사해 `git clone <URL>`로 내려받습니다.
2. Windows에 CPython **3.11 이상과 Tcl/Tk**를 설치합니다. Windows x64, CPython 3.14에서 설치와 실행을 확인했습니다. 게임패드 입력은 `requirements.txt`의 pygame-ce를 사용합니다.
3. 내려받은 폴더에서 **install.bat**를 한 번 실행합니다. 프로그램 전용 `.venv`가 자동 생성됩니다. 설치 후 **start.bat**를 실행합니다. 폴더명에 공백과 한글이 있어도 놓인 위치에서 실행할 수 있습니다.
4. GUI의 D3-G IPv4와 포트를 팀 환경에 맞게 입력하고 **설정 적용 및 저장**을 누릅니다. 저장 파일은 각 PC의 `config.json`입니다. `config.example.json`은 처음 실행할 때 쓰는 공유 기본값입니다.
5. ETS2와 Funbit Telemetry Server 3.2.5를 실행합니다. 브라우저에서 `http://127.0.0.1:25555/api/ets2/telemetry`를 열어 `game.connected`가 `true`인지 확인합니다. 게임을 직접 운전하고, Funbit 설정에서 테스트 Telemetry 옵션을 꺼 둡니다.
6. D3-G 수집기와 AI-G 영상 수집기를 먼저 실행합니다. GUI의 속도와 조향이 실제 조작을 따라오는지 확인한 후 **START**를 누릅니다. 장치 명령, 실제 라벨 확인과 종료 순서는 [데이터 수집 가이드](docs/COLLECTION_GUIDE.md)를 따릅니다.

## 조향 선택과 실시간 표시

![Windows PC1 Data Collector의 실제 대기 화면](docs/assets/pc1-collector.png)

위 화면은 로컬에서 실행한 앱의 대기 상태입니다. ETS2와 보드는 연결하지 않았습니다.

- **ETS2 적용 조향**, 기본 `truck.gameSteer`. 키보드 보간이나 시뮬레이션 보정이 반영된 조향을 읽습니다. 키보드를 사용할 때 이 옵션을 우선합니다.
- **ETS2 원시 조작**, `truck.userSteer`. 디지털 키의 입력은 끝값으로 바로 바뀔 수 있습니다. 데이터셋을 섞기 전에 어느 소스로 수집했는지 확인합니다.
- **게임패드 / 조이스틱**. 게임패드 목록에서 사람이 쓰는 장치를 선택하고 실제 조향축 번호를 지정합니다. RP2040-Zero의 HID 축을 고르면 AUTO OFF에서 값이 0에 머무를 수 있습니다. 장치 재연결 후에는 다시 선택하고 적용합니다.
- 실시간 화면에서 Funbit와 ETS2 상태, 조향 원본과 라벨, 속도, 가속·브레이크, HTTP 응답 간격, UDP 송신 수와 오류를 볼 수 있습니다. **UDP 송신 성공은 PC의 전송 호출 성공**을 뜻합니다. D3-G의 실제 수신은 보드 로그에서 확인합니다.
- **START / STOP**은 PC1의 수집 플래그를 바꿉니다. 입력 오류나 일시정지 등으로 정지하면 입력을 확인한 뒤 다시 START를 누릅니다. PC1의 세션 이름, 분할, 주행 종류, 메모는 로컬 로그용입니다. D3-G의 세션과 split은 보드에서 선택합니다.

## Windows 네트워크

PC1의 **설정 → 네트워크 및 인터넷 → 이더넷 → IP 할당**에서 팀과 합의한 IPv4 설정을 확인합니다. 예를 들어 보드가 `192.168.0.100/24`와 `192.168.0.101/24`라면 PC1도 충돌하지 않는 `192.168.0.x/24` 주소를 사용합니다. PC1은 D3-G로 UDP 10020을 송신하고, AI-G는 D3-G의 TCP 10010에 접속합니다. 보드의 실제 주소와 방화벽 규칙을 먼저 확인하세요.

## 수집 파일과 확인

- **D3-G**의 `<수집기 폴더>/datasets/<session>/raw/`에 `frames_raw/`, `label.csv`, `telemetry_raw.jsonl`, `frame_index.jsonl`이 저장됩니다. `--dataset-root`로 경로를 바꿀 수 있습니다.
- **PC1**은 이 폴더 아래 `logs/pc1_<시간>.jsonl`에 수집 세션별 송신·오류·Telemetry 시각을 저장합니다.
- 짧은 수동 주행에서 좌회전·중립·우회전 값과 가감속을 확인합니다. GUI·PC1 로그·D3-G 라벨의 조향 부호와 속도를 비교하세요. 특히 팀에서 사용하던 조향 방향과 최대 크기를 확인하고, 필요하면 방향 반전과 라벨 최대 크기를 조정합니다.

## 자주 발생하는 오류

| 증상 | 확인할 항목 |
|---|---|
| 설치나 창 실행 실패 | Python 설치 시 Tcl/Tk와 Windows launcher를 포함했는지 확인합니다. `install.bat` 및 `start.bat` 오류는 창에 남습니다. 기존 `.venv`가 다른 Python을 참조하면 해당 환경의 이름을 바꾼 후 다시 설치합니다. |
| Funbit 응답 없음 | 서버가 실행 중인지, GUI URL의 IP/포트/경로가 맞는지 브라우저로 확인합니다. |
| START 비활성 또는 자동 정지 | ETS2 연결·일시정지 상태를 확인합니다. 입력을 움직여 HTTP 값이 변하는지, 선택한 조향 소스와 축이 유효한지 확인합니다. 변경이 없는 응답은 기본 1초 뒤 오래된 것으로 처리합니다. |
| 조향이 0이거나 반대 | 운전 입력을 실제로 받는 장치를 선택하고 축을 움직입니다. 좌·우 부호, 중립, 최대 크기는 GUI에서 조정합니다. |
| UDP 송신은 되는데 저장이 안 됨 | D3-G 주소와 UDP 10020, AI-G TCP 10010 연결, COLLECT 상태와 `--telemetry-print` 로그를 확인합니다. UDP에는 수신 확인이 없습니다. |
| STOP 후 프레임이 잠시 저장됨 | normal 세션도 D3-G를 `--save-collect-off`로 시작합니다. 이 옵션이 없거나 OFF 패킷이 유실되면 D3-G가 마지막 ON을 만료 전까지 사용할 수 있습니다. |
| 일부 프레임이 전처리에서 탈락 | PC1 송신, D3-G 수신, 영상 인코딩 지연을 확인합니다. 자료의 준비 스크립트 기본 필터는 20 ms이며 D3-G 온라인 허용값과 다릅니다. 보드 로그의 `match_age_ms`를 확인합니다. |

## 테스트 및 업데이트

```bat
start.bat --check
.venv\Scripts\python.exe -m unittest discover -v
.venv\Scripts\python.exe -m tests.udp_listener --port 10020
```

마지막 명령은 별도 콘솔에서 실행합니다. GUI 목적지를 `127.0.0.1:10020`로 바꾸고 실제 Funbit 입력을 사용하면 보드로 보내지 않고 로컬 패킷을 볼 수 있습니다. 단위 테스트의 모의 서버·UDP는 loopback에서만 작동합니다.

팀원이 Git을 사용하면 `git switch main` 후 `git pull --ff-only`로 공용 안정 버전을 받습니다. ZIP 사용자는 최신 ZIP을 새 폴더에 풀고 설치합니다. 개인 설정은 이전 `config.json` 항목을 확인해 GUI에서 다시 입력하거나 호환되는 경우 복사합니다. `main`은 검증된 버전, `develop`은 기능 통합 브랜치입니다. `develop`에서 `feature/<이름>` 또는 `fix/<이름>` 브랜치를 만들고 테스트와 [CHANGELOG](CHANGELOG.md)를 갱신한 후 `develop`으로 Pull Request를 엽니다.

Windows 설치, Tkinter 창, 모의 Funbit HTTP와 UDP, JSONL 저장, 오류 정지, 원본 D3-G 수신 파싱과 matcher 라벨 매핑을 로컬에서 확인했습니다. 원본 연동 테스트 2개는 팀이 보유한 모듈 폴더를 환경변수 `TOPST_D3G_MODULES`로 지정하면 실행됩니다. 실장 D3-G 수신, AI-G 영상과의 타이밍, 수동 장치 축과 라벨 부호는 팀 환경에서 확인해야 합니다.

- [Funbit Telemetry 필드 문서](https://github.com/Funbit/ets2-telemetry-server/blob/master/Telemetry.md)
- [pygame-ce 조이스틱 문서](https://pyga.me/docs/ref/joystick.html)
- [비공개 저장소 팀원 초대 방법](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/inviting-collaborators-to-a-personal-repository)
