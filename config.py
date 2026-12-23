"""봇 전역 설정."""
from pathlib import Path

# 게임 창 제목 (작업 관리자/창 제목에 보이는 이름과 맞춰주세요)
WINDOW_TITLE = "LimbusCompany"

# 템플릿 이미지 폴더 (게임 해상도 기준으로 잘라낸 PNG)
TEMPLATE_DIR = Path(__file__).parent / "templates"
# 실행 중에 배운 이미지(글자로 찾은 테마팩 이름 등)를 저장하는 폴더. EXE에서는 set_base가 바꿈.
LEARNED_DIR = TEMPLATE_DIR

# 템플릿을 캡처한 기준 해상도. 실제 창 크기가 다르면 자동으로 스케일링합니다.
BASE_RESOLUTION = (1920, 1080)

# 템플릿 매칭 기본 임계값 (0~1, 높을수록 엄격)
MATCH_THRESHOLD = 0.85

# 루프 간격 / 동작 사이 딜레이 (초)
# 화면 판별이 빨라져서(≈75ms) 짧게. 클릭 후에는 고정 대기 대신 '화면이 바뀔 때까지' 기다림.
# 화면 판별이 약 6ms라서(위치 기억) 간격을 짧게 둬도 부담 없음.
LOOP_INTERVAL = 0.03
ACTION_DELAY = 0.08

# 마우스 이동 속도 배율 (1.0 = 사람 평균: 먼 버튼 약 0.6초 / 1.5 = 그 2/3 시간 / 2.0 = 절반)
# 이동 모양(휘어짐·멈칫·보정)은 그대로, 시간만 줄어듦. 너무 높이면 사람처럼 안 보임.
MOUSE_SPEED = 2.0

# 클릭 직전 멈칫 / 버튼을 누르고 있는 시간 (초). 사람은 보통 0.05~0.16 / 0.06~0.13
CLICK_MOVE_SPEED = 1.35  # 일반 클릭 이동만 가속. 드래그와 길게 누르기는 기존 속도 유지
CLICK_PAUSE = (0.02, 0.05)
CLICK_HOLD = (0.065, 0.015)     # (평균, 표준편차)

# 모르는 화면에서 '취소/닫기'(빠져나오기)나 위험 낱말 없는 '확인' 하나짜리 창을 눌러 볼지
GENERIC_BUTTONS = True

# 대기 중 마우스 미세 움직임 (마지막 위치 반경 약 15px, 불규칙하게). False = 가만히 있음
IDLE_JIGGLE = True

# 같은 상태가 이 시간(초) 이상 지속되면 '멈춤'으로 판단하고 복구 시도
STUCK_TIMEOUT = 60

# 거던 설정(편성·가호·기프트·테마팩 난이도·이벤트 규칙)은 bot/profiles.py
# 전투는 전부 P + Enter, 상점은 화상 구매·합성 후 4층부터 강화.

# 다음 화면을 미리 예상해서, 그 화면에서 누를 버튼 근처로 마우스를 미리 옮겨 둘지
PREMOVE = False  # 동기식 사전 이동은 다음 화면 판별을 지연시킨다.
PREMOVE_PROB = 0.70              # 루틴 단조로움 방지: premove 수행 확률
HESITATE_PROB = 0.0             # 드물게 클릭 전 잠깐 망설이는 확률
HESITATE_RANGE = (0.20, 0.55)    # 망설임 시간 범위(초)
WINDMOUSE_PROB = 0.50            # 1차 이동 시 WindMouse 물리 궤적 혼합 비율 (나머지: 베지어)

# 전투 P와 Enter 사이 랜덤 간격(초)
BATTLE_KEY_GAP = (0.09, 0.24)

THEME_REFRESH_MAX = 3   # 테마팩 새로고침 최대 횟수

# 봇 정지 핫키
STOP_HOTKEY = "f10"
PAUSE_HOTKEY = "f9"

# 반복할 거울 던전 횟수 (0 = 무한)
MAX_RUNS = 0

# 디버그: 매칭 결과 로그/스크린샷 저장
DEBUG = True
# 막혔을 때 스크린샷과 함께 분석 보고서(.txt)도 저장 (한 번에 약 0.5~1초)
DEBUG_REPORT = True
DEBUG_DIR = Path(__file__).parent / "debug"


def set_base(base: Path, frozen: bool) -> None:
    """실행 파일(또는 launcher.py)이 있는 폴더 기준으로 경로를 정함.

    EXE 하나만 복사해 쓰면 내장 templates는 임시 폴더(_MEI…)에 풀렸다가 종료할 때 지워진다.
    그래서 EXE에서 배운 이미지는 항상 EXE 옆 learned_templates에 저장한다.
    """
    global TEMPLATE_DIR, LEARNED_DIR, DEBUG_DIR
    if not frozen or (base / "templates" / "elements.json").is_file():
        TEMPLATE_DIR = base / "templates"
    LEARNED_DIR = base / "learned_templates" if frozen else TEMPLATE_DIR
    DEBUG_DIR = base / "debug"


# 점검용: 이 화면 이름(State)에 도착하면 봇이 멈춤 (main.py --stop-at SHOP)
STOP_AT: set = set()
