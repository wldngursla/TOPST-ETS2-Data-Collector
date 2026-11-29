# 학습 데이터 수집 가이드

## 실행 순서

1. PC1에서 ETS2와 Funbit Telemetry Server를 실행합니다. 자동 조향을 끄고 실제 수동 운전 입력을 확인합니다. PC1 수집기는 게임에 조작 명령을 쓰지 않습니다.
2. **D3-G**에서 제공받은 수집기의 배치 상태를 확인합니다. `collect_dave2_episode.sh`가 있는 폴더에 정상 철자의 `collection_modules/`가 있어야 합니다. 제공 압축본의 `tools/collection_modues/`를 로컬 배포 사본에서 그 이름으로 배치하고, 수집기 폴더의 한 단계 위에 `common/`과 `configs/`를 둡니다. Python 3.10 이상을 사용합니다. 아래 예시는 보드에 배치한 수집기 디렉터리에서 실행합니다.

   ```bash
   bash ./collect_dave2_episode.sh --split train --driving-type normal \
     --session-name train_normal_01 --save-collect-off --telemetry-print
   ```

   회복 주행은 `--driving-type recovery --session-name train_recovery_01`을 사용합니다. recovery 모드는 OFF에서 ON으로 바뀔 때 에피소드 번호를 증가시킵니다. `--split val`과 `--split test`는 별도 주행 세션에서 수집합니다.

3. **AI-G**에서 장치에 설치된 `topst-nn-server.collect`를 실행합니다. 아래는 실행 파일이 있는 디렉터리에서 실행하는 예시입니다. 카메라 경로·보드 IP는 현장 설정을 확인하세요.

   ```bash
   ./topst-nn-server.collect --d3g-host 192.168.0.101 --frame-port 10010 \
     --camera-device /dev/video2 --jpeg-quality 90 --send-every 1
   ```

4. **PC1**에서 `start.bat`로 수집기 GUI를 엽니다. AI-G가 D3-G의 TCP에 접속하고 GUI에서 수동 조향/속도가 변하는 것을 확인합니다. 좌·우·중립, 저속 가감속을 짧게 시험하고 **START**를 누릅니다. D3-G에 수신 로그와 저장 프레임이 표시되는지 확인합니다.
5. **STOP**을 누른 후 D3-G에 OFF가 들어왔는지 확인합니다. AI-G 영상 수집기와 D3-G 수집기는 각 터미널에서 Ctrl+C로 종료합니다. `raw/label.csv`의 `frame_path`가 JPEG에 대응하는지, `label_x`와 `speed_kmh`가 주행과 일치하는지 확인합니다. 복사할 때 세션 디렉터리 전체를 유지합니다.

이 명령과 옵션은 제공된 `collect_dave2_episode.sh`, `src/collection_main.c`에서 확인했습니다. 보드의 장치 경로·설치 상태 및 실제 주행 시험은 팀 환경에서 확인합니다.

## 값과 시간 기준

| UDP 키 | 타입과 의미 |
|---|---|
| `seq`, `timestamp_ms` | 정수. 송신 일련번호와 PC1의 Unix epoch 밀리초. Funbit 응답을 받은 PC1 시각은 로컬 로그의 `telemetry_received_ms`에 따로 남김. |
| `collect_on`, `paused` | 활성 패킷은 JSON 불리언. 입력을 잃었을 때 OFF 패킷의 알 수 없는 `paused` 값은 null. |
| `joystick_x_raw`, `joystick_x` | 활성 패킷의 실수. 원시 −1~+1, 변환값 기본 −127~+127. D3-G matcher가 후자를 CSV `label_x`로 그대로 기록. 결측값을 0으로 만든 뒤 활성 송신하지 않음. |
| `speed_kmh` | `truck.speed`를 km/h 그대로 송신. 후진은 음수. |
| `throttle`, `brake` | `gameThrottle`, `gameBrake`의 0~1 값. 없으면 활성 패킷에서도 0으로 대체. |
| `rpm`, `gear` | 엔진 RPM 소수점 이하 제거, 물리 기어 정수. 없으면 0. |

조향 보정은 원시값에서 중립을 뺀 뒤 해당 방향의 중립~끝점 폭으로 나눕니다. 결과를 −1~+1에 제한하고, 방향 반전과 라벨 최대 크기를 적용합니다. 초기 설정은 `label = -127 × gameSteer`입니다. Funbit 조향은 시계 반대 방향이 양수이므로 이 초기값은 우측 조향을 양수로 표시합니다. 기존 학습 데이터의 정확한 방향과 스케일은 원본 수동 세션이 없어 현장에서 비교해야 합니다. 자료의 Step 1 필터는 기본 ±127이며 일부 별도 설정은 ±60입니다.

기본 폴링과 송신은 각각 **60 Hz 목표**입니다. 별도 스레드에서 실행하며 최신 HTTP 샘플을 송신합니다. Windows 스케줄링과 HTTP 지연에 따라 같은 샘플이 연속 송신될 수 있습니다. 기본 250 ms 동안 유효 HTTP 응답이 없거나 1초간 전체 JSON이 변하지 않으면 종료합니다. Funbit 공개 스키마의 게임 시각은 실제 프레임 시퀀스가 아니므로 동일 응답 감지는 휴리스틱입니다. 정차 상태에서도 변경이 없으면 정지할 수 있습니다.

D3-G는 영상 TCP payload를 읽은 시각과 가장 최근 Telemetry의 **D3-G 수신 시각**으로 매칭하며 온라인 허용 기본값은 300 ms입니다. PC1 송신 시각은 로그 비교에 사용합니다. 데이터 정리 단계의 기본 20 ms 필터, 카메라 인코딩·전송 지연, PC1과 D3-G 시계 차이를 실제 세션 로그에서 별도로 확인하세요. UDP는 유실되거나 순서가 바뀔 수 있고 기존 D3-G는 최근 수신 패킷을 사용합니다. STOP이나 입력 오류 시 OFF를 3회 보내지만 수신을 보장하지 않습니다.

## 현장 첫 수집 완료 기준

- PC1 GUI의 원본 조향·라벨·속도가 수동 조작에 맞게 반응합니다. 좌/우를 주행 영상과 비교해 부호를 검증합니다.
- D3-G에서 TCP 영상과 UDP Telemetry 모두 수신하고 저장 이미지와 CSV 행이 대응합니다.
- 일시정지·구동 중지 후 D3-G 로그에서 OFF 또는 매칭 만료를 확인합니다.
- 일정한 속도와 조향 변화를 포함한 짧은 세션에서 프레임-입력 대응과 준비 단계의 탈락 비율을 확인한 후 본 수집으로 넘어갑니다.
