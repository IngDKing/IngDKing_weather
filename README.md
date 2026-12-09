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

## 사이트별 구현·검증 현황
| 사이트 | 방식 | 상태 |
|---|---|---|
| yr.no | MET Norway Locationforecast API | 구현. 실제 응답 대조 **미검증** |
| BBC | weather-broker 집계 JSON(강수량 mm 미제공) | 구현. 실제 응답 대조 **미검증** |
| AccuWeather | 공식 API(키 필요) | 구현. **미검증** |
| weather.com | TWC API v3(키 필요) | 구현. **미검증** |
| Windy | Point Forecast API v2(키 필요) | 구현. **미검증** |
| tenki.jp | HTML | **미구현** — 실제 페이지 구조 확인 불가 |
| Meteo-France | 비공개 웹 API | **미구현** — 실제 응답 구조 확인 불가 |
| Naver | HTML | **미구현** — 실제 페이지 구조 확인 불가 |
