"""경고·오류 코드 체계. 모든 경고·오류·중단은 여기 등록된 코드로만 기록한다.

코드 = 영역-번호. 번호의 첫 자리가 등급이다.
  1xx 안내   스스로 해결한 대체 동작. 경고는 아니지만 횟수를 세어 보고서에 남긴다.
  2xx 경고   한 번 실패했고 자동으로 다시 시도한다.
  3xx 오류   비정상이 확실하지만 실행은 계속한다.
  9xx 중단   더 진행하면 위험하거나 불가능해서 멈춘다.

사용법
  codes.report("MAP-202", "목표 (%d, %d)", x, y)     기록만
  raise codes.fail("ENT-902", "현재 편성 %s", name)   중단
  raise codes.transient("OCR-201", ...)              실행 루프가 잠시 쉬고 다시 시도
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

NOTICE = 25
logging.addLevelName(NOTICE, "NOTICE")

AREAS = {
    "SYS": ("app", "실행 환경"), "CAP": ("screen", "화면 캡처"), "OCR": ("ocr", "글자 인식"),
    "WCH": ("watch", "정체 감시"), "SIT": ("situation", "모르는 화면"), "ENT": ("entry", "입장·편성"),
    "THM": ("theme", "테마팩"), "MAP": ("map", "지도"), "EVT": ("events", "이벤트"),
    "RWD": ("reward", "보상·기프트"), "SHP": ("shop", "상점"), "FUS": ("fusion", "합성"),
    "UPG": ("upgrade", "강화"), "BTL": ("battle", "전투"), "RUN": ("run", "판 진행"),
}
GRADES = {"1": (NOTICE, "안내"), "2": (logging.WARNING, "경고"),
          "3": (logging.ERROR, "오류"), "9": (logging.CRITICAL, "중단")}


@dataclass(frozen=True)
class Code:
    id: str
    title: str
    action: str          # 프로그램이 스스로 하는 일
    guide: str = ""      # 사용자가 할 일 (없으면 조치 불필요)

    @property
    def area(self) -> str:
        return self.id[:3]

    @property
    def level(self) -> int:
        return GRADES[self.id[4]][0]

    @property
    def grade(self) -> str:
        return GRADES[self.id[4]][1]


_GAME = "게임이 켜져 있고 창이 가려지거나 최소화되지 않았는지 확인하세요."
_ZIP = "debug/최근오류.zip으로 원인을 확인하세요."

CODES: dict[str, Code] = {c.id: c for c in (
    # ---- 실행 환경 ----
    Code("SYS-101", "단축키를 대체 방식으로 등록", "단일 키 감지로 F9·F10을 등록한다"),
    Code("SYS-102", "진행 중이던 판을 이어받음", "저장된 층과 보유 기프트를 복원한다"),
    Code("SYS-103", "일시 오류에서 회복", "정상 진행을 확인하고 오류 횟수를 초기화한다"),
    Code("SYS-201", "판 정보 저장 실패", "다음 동작 뒤에 다시 저장한다"),
    Code("SYS-202", "진단 기록 실패", "기록 없이 매크로만 계속한다", "Windows 보안의 ‘제어된 폴더 액세스’에서 이 프로그램을 허용하거나 문서 밖의 폴더로 옮기세요."),
    Code("SYS-203", "게임 화면이 16:9가 아님", "그대로 진행한다", "게임 해상도를 1920x1080으로 맞추세요."),
    Code("SYS-901", "게임 창을 찾을 수 없음", "실행을 시작하지 않는다", "림버스 컴퍼니를 먼저 켜세요."),
    Code("SYS-902", "필수 화면 템플릿 누락", "실행을 시작하지 않는다", "ZIP을 새 폴더에 다시 푸세요."),
    Code("SYS-903", "일시 오류가 반복됨", "재시도 한도를 넘어 멈춘다", _GAME),
    Code("SYS-999", "분류되지 않은 예외", "진단 자료를 남기고 멈춘다", _ZIP),
    # ---- 화면 캡처 ----
    Code("CAP-201", "화면 캡처 실패", "간격을 늘려 가며 다시 캡처한다", "화면 잠금이나 관리자 권한 창이 떠 있는지 확인하세요."),
    Code("CAP-202", "게임 창이 사라짐", "창을 다시 찾는다", _GAME),
    # ---- 글자 인식 ----
    Code("OCR-201", "글자 인식 응답 시간 초과", "인식 엔진을 다시 켜고 재시도한다"),
    Code("OCR-202", "글자 인식 서버 오류", "인식 엔진을 다시 켜고 재시도한다"),
    Code("OCR-901", "한국어 글자 인식을 쓸 수 없음", "실행을 멈춘다", "Windows 설정의 언어에서 한국어 광학 문자 인식을 설치하세요."),
    # ---- 정체 감시 ----
    Code("WCH-201", "한 단계에 너무 오래 머무름", "재인식 → 안전 버튼 → ESC 순서로 복구한다"),
    Code("WCH-202", "모르는 화면이나 로딩이 끝나지 않음", "재인식 → 안전 버튼 → ESC 순서로 복구한다"),
    Code("WCH-203", "두 단계를 오가며 진행하지 못함", "재인식 → 안전 버튼 → ESC 순서로 복구한다"),
    Code("WCH-204", "전투 화면이 바뀌지 않음", "화면을 다시 인식한다. 전투 중에는 ESC를 누르지 않는다"),
    Code("WCH-205", "한 층에 너무 오래 머무름", "재인식 → 안전 버튼 → ESC 순서로 복구한다"),
    Code("WCH-301", "15초 간격 화면이 같음", "30초 이상 이어지면 정체 복구를 앞당긴다"),
    Code("WCH-901", "정체 복구 실패", "세 번 복구한 뒤에도 그대로여서 멈춘다", _ZIP),
    # ---- 모르는 화면 ----
    Code("SIT-201", "모르는 화면에서 안전 버튼을 누름", "취소·닫기나 하나뿐인 확인만 누른다"),
    # ---- 입장·편성 ----
    Code("ENT-201", "구멍런 편성을 목록에서 못 찾음", "현재 편성으로 진행한다", "편성 이름에 구멍을 넣으세요."),
    Code("ENT-202", "화상·진동 #1 편성 확인 실패", "3초 뒤 한 번 더 확인한다"),
    Code("ENT-901", "쌍구멍런 편성을 찾을 수 없음", "실행을 멈춘다", "편성 이름에 쌍구멍을 넣으세요."),
    Code("ENT-902", "화상·진동 #1 편성이 아님", "다른 편성으로 진행하지 않고 멈춘다", "화상·진동 #1을 편성 목록 맨 위에 두세요."),
    Code("ENT-903", "별빛의 코스트 전환 해제 실패", "별빛을 지키기 위해 멈춘다"),
    Code("ENT-904", "시작 기프트를 찾을 수 없음", "실행을 멈춘다"),
    Code("ENT-905", "시작 기프트 선택 상태 불일치", "실행을 멈춘다"),
    Code("ENT-906", "관측 기프트를 확인할 수 없음", "실행을 멈춘다"),
    # ---- 테마팩 ----
    Code("THM-201", "팩 이름을 못 읽음", "가장 왼쪽 기본 위치를 쓴다"),
    Code("THM-202", "팩을 끌어도 화면이 그대로임", "다시 끈다"),
    Code("THM-203", "관측 창에서 찾을 팩을 모름", "취소하고 가장 왼쪽 팩을 고른다"),
    Code("THM-204", "관측 창에 원하는 팩이 없음", "취소하고 가장 왼쪽 팩을 고른다"),
    Code("THM-205", "배운 테마팩 이미지를 저장하지 못함", "이번 실행에서만 쓰고 다음 실행 때 다시 찾는다",
         "Windows 보안의 ‘제어된 폴더 액세스’에서 이 프로그램을 허용하거나 문서 밖의 폴더로 옮기세요."),
    Code("THM-901", "쌍구멍런 5층 뒤에 테마팩 화면이 열림", "실행을 멈춘다"),
    # ---- 지도 ----
    Code("MAP-101", "그림을 모르는 칸을 연결선으로 복원", "격자와 연결선으로 위치를 정한다"),
    Code("MAP-102", "축소 입력이 먹지 않음", "잠시 뒤 다시 축소한다"),
    Code("MAP-103", "전체 경로 없이 바로 옆 칸으로 진행", "다음 칸에서 전체 경로를 다시 계산한다"),
    Code("MAP-104", "층 기록을 화면에 맞춤", "같은 값을 두 번 읽은 뒤에만 고친다"),
    Code("MAP-105", "입장 버튼을 글자로 찾음", "글자 위치로 입장한다"),
    Code("MAP-201", "새 층 지도를 시간 안에 확인하지 못함", "고른 테마팩의 층을 믿고 진행한다"),
    Code("MAP-202", "계산한 칸에 들어가지 못함", "경로를 버리고 다시 계산한다"),
    Code("MAP-203", "입장을 눌렀지만 화면이 넘어가지 않음", "경로를 유지하고 같은 칸을 다시 누른다"),
    Code("MAP-204", "전체 지도를 분석하지 못함", "바로 옆 칸을 찾아 진행한다"),
    Code("MAP-205", "들어갈 칸을 찾지 못함", "잠시 뒤 다시 분석한다"),
    # ---- 이벤트 ----
    Code("EVT-101", "판정 확률을 다시 읽어 복구", "확대 판독이나 새 화면으로 읽는다"),
    Code("EVT-201", "안전한 선택지가 없음", "고르지 않고 다시 읽는다"),
    Code("EVT-202", "고른 선택지를 다시 못 찾음", "처음부터 다시 읽는다"),
    Code("EVT-203", "눌러도 이벤트 화면이 그대로임", "3초 뒤 다시 판단한다"),
    Code("EVT-204", "판정 확률을 못 읽음", "1.5초 뒤 다시 읽는다"),
    Code("EVT-205", "판정 확률 미인식이 이어짐", "임의로 고르지 않고 화면을 다시 판별한다"),
    Code("EVT-206", "같은 선택지를 눌러도 화면이 그대로임", "그 선택지를 빼고 다시 고른다"),
    # ---- 보상·기프트 ----
    Code("RWD-201", "관측 기프트를 못 찾음", "확정하지 않고 다시 찾는다"),
    Code("RWD-202", "좋은 카드가 모자람", "감점이 가장 낮은 카드로 채운다"),
    Code("RWD-203", "기프트가 덜 선택됨", "선택 상태를 다시 읽고 마저 고른다"),
    Code("RWD-901", "기프트 선택 개수를 확인할 수 없음", "잘못 확정하지 않도록 멈춘다", _ZIP),
    Code("RWD-902", "고를 수 있는 기프트 카드가 부족함", "실행을 멈춘다", _ZIP),
    # ---- 상점 ----
    Code("SHP-201", "키워드 새로고침 창이 안 열림", "새로고침을 끝내고 합성으로 넘어간다"),
    Code("SHP-202", "새로고침 가격을 못 읽음", "유료 새로고침을 하지 않는다"),
    Code("SHP-203", "나가기 확인 창을 못 찾음", "떠 있는 창을 닫고 다시 나간다"),
    Code("SHP-204", "낸 값이 진열 가격과 다름", "획득 창의 이름으로 기록하고 진열을 다시 읽는다"),
    Code("SHP-901", "상점에서 편성을 바꿀 수 없음", "실행을 멈춘다"),
    Code("SHP-902", "보스전 준비 코스트 부족", "실행을 멈춘다"),
    # ---- 합성 ----
    Code("FUS-101", "배지가 잘린 칸을 재료에서 제외", "화상 여부를 확인할 수 없어 보호한다"),
    Code("FUS-102", "목록을 다시 읽고 한 번 재계획", "합성 창을 다시 열어 처음부터 읽는다"),
    Code("FUS-103", "합성 직후 빛이 남은 칸을 재료에서 제외", "화상 배지가 가려졌을 수 있어 보호한다"),
    Code("FUS-104", "합성 결과 이름을 알아보지 못함", "읽은 글자 그대로 기록하고 사진을 남긴다"),
    Code("FUS-201", "스크롤 전후 목록을 못 맞춤", "읽은 칸까지만 쓴다"),
    Code("FUS-202", "재료 칸을 다시 못 찾음", "누르지 않고 이번 합성을 취소한다"),
    Code("FUS-203", "보호 대상이 재료에 포함됨", "누르기 전에 취소한다"),
    Code("FUS-204", "예상 등급이 계획과 다름", "재료를 빼고 취소한다"),
    Code("FUS-205", "합성 창이 안 열림", "이번 상점의 합성을 건너뛴다"),
    Code("FUS-206", "소원 빌기 전환 실패", "그대로 진행한다"),
    # ---- 강화 ----
    Code("UPG-101", "강화할 기프트를 못 찾음", "강화하지 않고 창을 닫는다. 전후 사진을 남긴다"),
    Code("UPG-102", "++를 고를 수 없음", "강화하지 않고 취소한다. 전후 사진을 남긴다"),
    Code("UPG-201", "강화 창이 안 열림", "이번 상점의 강화를 건너뛴다"),
    Code("UPG-202", "강화 뒤 코스트를 확인하지 못함", "성공으로 치지 않고 강화를 끝낸다"),
    # ---- 전투 ----
    Code("BTL-201", "스테이지 재도전", "ESC 메뉴에서 재도전한다"),
    Code("BTL-202", "스킬 드래그 연결 실패", "슬롯을 눌러 연결한다"),
    Code("BTL-901", "출전 수감자를 확인할 수 없음", "실행을 멈춘다", "전투 편성 화면에서 다시 시작하세요."),
    Code("BTL-902", "구멍 E.G.O.를 지정하지 못함", "실행을 멈춘다", _ZIP),
    Code("BTL-903", "스테이지 재도전 실패", "실행을 멈춘다", _ZIP),
    # ---- 판 진행 ----
    Code("RUN-101", "패배한 판은 완료로 세지 않음", "패배 횟수로 따로 기록한다"),
    Code("RUN-201", "주간 추가 보상 미사용 확인 창", "하드에서는 취소하고 다시 켠다"),
    Code("RUN-202", "주간 추가 보상 상태가 다름", "수령하지 않고 다시 맞춘다"),
    Code("RUN-901", "연속으로 패배함", "헛되이 반복하지 않도록 멈춘다", "편성과 장비를 확인하세요."),
)}


class BotError(RuntimeError):
    """등록된 코드를 가진 중단."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.info = CODES[code]
        self.code, self.detail = code, detail
        super().__init__(f"[{code}] {self.info.title}" + (f" — {detail}" if detail else ""))


class TransientError(BotError):
    """잠시 뒤 다시 하면 풀릴 수 있는 오류 (캡처·OCR). 실행 루프가 재시도한다."""


def _format(detail: str, args) -> str:
    return detail % args if args else detail


def report(code: str, detail: str = "", *args, **data) -> None:
    info = CODES[code]
    text = _format(detail, args)
    logging.getLogger(AREAS[info.area][0]).log(
        info.level, "%s", info.title + (f" — {text}" if text else ""),
        extra={"code": code, "data": data}, stacklevel=2)


def fail(code: str, detail: str = "", *args) -> BotError:
    return BotError(code, _format(detail, args))


def transient(code: str, detail: str = "", *args) -> TransientError:
    return TransientError(code, _format(detail, args))


def markdown() -> str:
    """docs/ERROR_CODES.md 내용. python -m bot.codes 로 다시 만든다."""
    out = ["# 경고·오류 코드", "",
           "코드는 `영역-번호`이고 번호의 첫 자리가 등급입니다. "
           "1은 안내, 2는 경고, 3은 오류, 9는 중단입니다.",
           "이 문서는 `python -m bot.codes`로 자동 생성합니다.", ""]
    for area, (_, name) in AREAS.items():
        rows = [c for c in CODES.values() if c.area == area]
        out += [f"## {area} · {name}", "", "| 코드 | 등급 | 뜻 | 자동 동작 | 직접 할 일 |", "|---|---|---|---|---|"]
        out += [f"| `{c.id}` | {c.grade} | {c.title} | {c.action} | {c.guide or '없음'} |" for c in rows]
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    from pathlib import Path
    target = Path(__file__).resolve().parents[1] / "docs" / "ERROR_CODES.md"
    target.write_text(markdown(), encoding="utf-8")
    print(target, len(CODES))
