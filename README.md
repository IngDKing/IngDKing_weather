# weather_avg — 서울 다중 사이트 평균 기상 예측 (텍스트 출력)

표준 라이브러리만 사용(Python 3.11+). 설계·메모리 산정은 `DESIGN.md` 참고.

## 실행
```bash
python3 -m weather_avg                         # 1/3/7/10/14일 요약 + 일별 + 시간별(14일)
python3 -m weather_avg --period 3 --hourly-days 1
python3 -m weather_avg --repeat 0 --interval 1800   # 30분마다 계속 실행(Ctrl+C 종료)
```
API 키가 필요한 소스는 환경변수로 키를 주면 사용합니다:
`ACCUWEATHER_API_KEY`, `WEATHERCOM_API_KEY`, `WINDY_API_KEY`. MET Norway(yr.no)는 이용약관상
연락처 기재를 권장하므로 `WEATHER_AVG_CONTACT`(예: 이메일/URL)를 설정하세요.

종료코드: 0 정상, 2 사용 가능한 소스 없음, 3 메모리 부족, 130 사용자 중단, 1 기타 오류.

## 출력 구성
* `[소스]` 사이트별 상태(정상/건너뜀/실패와 사유, 시간·일 커버리지)
* `[기간 요약]` 1·3·7·10·14일: 최저/최고/평균기온, 강수 합계, 평균 습도, 평균 풍속, 자료 일수
* `[일별]` 날짜별 사이트 평균과 기여 사이트 수
* `[시간별]` 매시 기온·습도·풍속·강수의 사이트 평균과 직전 시간 대비 변화량, 기여 사이트 수

## 테스트
```bash
python3 -m unittest discover -s tests -t . -v
python3 -m tests.soak --seconds 600
```

## 사이트별 구현·검증 현황 (2026-12-09 실제 응답으로 확인)
| 사이트 | 방식 | 제공 범위 | 상태 |
|---|---|---|---|
| yr.no | MET Norway Locationforecast API | 약 9~10일, 1h→6h | **실제 응답 대조 완료** |
| BBC | weather-broker 집계 JSON(비공식) | 10일, 1h (강수량 mm 없음) | **실제 응답 대조 완료** |
| tenki.jp | HTML 표 | 오늘 + 7일, 일별(최고/최저/습도/풍속, 강수량 없음) | **실제 페이지 대조 완료** |
| Naver | 페이지 내장 JSON(기상청 동네예보, 서울 중구) | 시간별 약 56h + 주간 10일 최고/최저 | **실제 페이지 대조 완료** |
| AccuWeather | 공식 API(키 필요) | 무료 키: 12시간 + 5일 | 구현, 키가 없어 **미검증** |
| weather.com | TWC API v3(키 필요) | 2일 시간별 + 15일 | 구현, 키가 없어 **미검증** |
| Windy | Point Forecast API v2(키 필요) | 약 10일, 3h | 구현, 키가 없어 **미검증** |
| Meteo-France | 공개 API 없음 | — | **미구현**: 페이지 세션 토큰으로 내부 API를 호출해야 해 보류 |

* 네이버 강수량 `~1`(1mm 미만)은 0.5mm, `a~b` 구간은 중간값으로 환산(근사).
* HTML/내장 JSON 방식(tenki.jp, Naver, BBC)은 사이트 개편 시 깨질 수 있습니다. 깨지면 해당 사이트만 '실패'로 표시되고 나머지로 계속 계산합니다.
* 14일 중 11~14일차는 현재 무료 소스로는 자료가 없습니다(키가 있는 weather.com 15일 예보로 채울 수 있음).
