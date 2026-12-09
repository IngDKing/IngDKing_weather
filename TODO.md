# 다음 작업 (2026-12-09 기준)

## 현재 상태
* 동작·실데이터 검증 완료: yr.no, BBC, tenki.jp, Naver
* 구현됐으나 API 키가 없어 미검증: AccuWeather, weather.com, Windy
* 미구현: Meteo-France (공개 API 없음, 세션 토큰 방식은 보류 — 사용자 결정 필요)
* 테스트 35개 통과, 10분 장시간 테스트에서 메모리 증가 없음

## 남은 일
1. API 키 발급 후 환경에 등록 → 실제 응답으로 파서 검증
   `ACCUWEATHER_API_KEY`, `WEATHERCOM_API_KEY`, `WINDY_API_KEY`
2. `WEATHER_AVG_CONTACT`(MET Norway 이용약관 권장 연락처) 설정
3. 11~14일차 자료 보강 (무료 소스에는 없음, weather.com 15일 예보로 가능)
4. Meteo-France 포함 여부 결정
5. 사이트 구성 변화로 평균이 급변하는 구간 처리 방안 검토(현재는 기여 사이트 수 n 표시)

## 다시 시작할 때
* 클라우드 환경 네트워크 허용 목록에 날씨 사이트가 남아 있는지 확인
* `python3 -m unittest discover -s tests -t .` 로 테스트 통과 확인
