"""离线单元测试：解析、格式化与默认地点匹配（不访问网络）。"""

import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("weather_core", ROOT / "weather.py")
weather = importlib.util.module_from_spec(_spec)
sys.modules["weather_core"] = weather
_spec.loader.exec_module(weather)


class DefaultLocationTest(unittest.TestCase):
    def setUp(self):
        self.loc = weather.LocationConfig(
            name="示例市",
            short="示例市",
            aliases=["示例城", "示例市"],
            label="中国 某省 示例市",
            latitude=39.9042,
            longitude=116.4074,
            weather_cn_code="101010100",
        )
        self.settings = weather.WeatherSettings(default_location=self.loc)

    def test_empty_city_uses_default(self):
        self.assertIs(weather._match_default("", self.loc), self.loc)

    def test_exact_alias_matches(self):
        self.assertIs(weather._match_default("示例城", self.loc), self.loc)
        self.assertIs(weather._match_default("示例市", self.loc), self.loc)

    def test_other_city_does_not_match(self):
        self.assertIsNone(weather._match_default("北京", self.loc))

    def test_unconfigured_location_does_not_match(self):
        self.assertIsNone(weather._match_default("", weather.LocationConfig()))


class ChinaWeatherParseTest(unittest.TestCase):
    PAGE_7D = """
    <div id="7d" class="c7d"><ul class="t clearfix">
    <li class="sky skyid lv3 on">
      <h1>23日（今天）</h1>
      <p title="多云" class="wea">多云</p>
      <p class="tem"><span>-1</span>/<i>-18℃</i></p>
      <p class="win"><em><span title="东风" class="E"></span><span title="西北风" class="NW"></span></em><i>&lt;3级转3-4级</i></p>
    </li>
    <li>
      <h1>24日（明天）</h1>
      <p title="多云转晴" class="wea">多云转晴</p>
      <p class="tem"><span>-7</span>/<i>-21℃</i></p>
      <p class="win"><em><span title="西北风" class="NW"></span></em><i>5-6级</i></p>
    </li>
    </ul></div>
    """

    PAGE_15D = """
    <div id="15d"><ul class="t clearfix">
    <li class="t">
      <span class="time">周三（30日）</span>
      <span class="wea">阴转多云</span>
      <span class="tem"><em>-5℃</em>/-15℃</span>
      <span class="wind">西北风</span>
      <span class="wind1">3-4级</span>
    </li>
    </ul></div>
    """

    def test_parse_7d(self):
        days = weather.parse_7d(self.PAGE_7D)
        self.assertEqual(len(days), 2)
        self.assertIn("23日（今天） 多云 -1/-18℃ 东风转西北风", days[0])
        self.assertIn("<3级转3-4级", days[0])
        self.assertIn("24日（明天） 多云转晴 -7/-21℃ 西北风 5-6级", days[1])

    def test_parse_15d(self):
        days = weather.parse_15d(self.PAGE_15D)
        self.assertEqual(days, ["周三（30日） 阴转多云 -5/-15℃"])

    def test_parse_js_var(self):
        page = 'var cityDZ ={"a":1};var dataSK ={"temp":"-5","weather":"晴"};var dataZS ={"zs":{}};'
        self.assertEqual(weather._parse_js_var(page, "dataSK")["weather"], "晴")
        with self.assertRaises(weather.WeatherError):
            weather._parse_js_var(page, "missing")

    def test_format_china_weather(self):
        text = weather.format_china_weather(
            "示例市",
            {"weather": "晴", "temp": "-5", "WD": "东南风", "WS": "2级", "SD": "44%", "aqi": "58"},
            {"ct_hint": "寒冷", "gm_hint": "易发"},
            [{"title": "寒潮蓝色预警"}],
            ["23日（今天） 多云 -1/-18℃"],
            ["周三（30日） 阴转多云 -5/-15℃"],
        )
        self.assertIn("示例市 | 中国天气网 weather.com.cn 实况", text)
        self.assertIn("当前实况: 晴 -5°C 东南风/2级 湿度44% AQI 58", text)
        self.assertIn("预警: 寒潮蓝色预警", text)
        self.assertIn("生活指数: 穿衣寒冷；感冒易发", text)
        self.assertIn("未来7天: 23日（今天） 多云 -1/-18℃", text)
        self.assertIn("8-15天趋势: 周三（30日） 阴转多云 -5/-15℃", text)
        self.assertIn("来源 中国天气网", text)


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.loc = weather.LocationConfig(
            name="示例市", short="示例市", aliases=["示例城"], label="示例市",
            latitude=39.9042, longitude=116.4074, weather_cn_code="101010100",
        )
        self.settings = weather.WeatherSettings(default_location=self.loc)
        self._orig_cn = weather.weather_china
        self._orig_om = weather._open_meteo
        weather.weather_china = lambda loc, st: "CN"
        weather._open_meteo = lambda city, region, lat, lon, st, loc: "OM"

    def tearDown(self):
        weather.weather_china = self._orig_cn
        weather._open_meteo = self._orig_om

    def test_default_city_uses_china_weather(self):
        self.assertEqual(weather.get_weather("示例城", "", "", "", self.settings), "CN")

    def test_empty_city_uses_china_weather(self):
        self.assertEqual(weather.get_weather("", "", "", "", self.settings), "CN")

    def test_matching_coordinates_use_china_weather(self):
        self.assertEqual(
            weather.get_weather("示例市", "", "39.9042", "116.4074", self.settings), "CN"
        )

    def test_other_city_uses_open_meteo(self):
        self.assertEqual(weather.get_weather("北京", "", "", "", self.settings), "OM")

    def test_other_coordinates_use_open_meteo(self):
        self.assertEqual(
            weather.get_weather("示例市", "", "31.23", "121.47", self.settings), "OM"
        )


def _fake_forecast():
    return {
        "timezone": "Asia/Shanghai",
        "current": {
            "time": "2026-12-28T16:00", "weather_code": 0, "temperature_2m": 1.0,
            "apparent_temperature": 0.0, "relative_humidity_2m": 40,
            "wind_speed_10m": 5.0, "wind_direction_10m": 90, "precipitation": 0.0,
            "cloud_cover": 0, "surface_pressure": 1000.0,
        },
        "daily": {
            "time": ["2026-12-28"], "weather_code": [0],
            "temperature_2m_max": [2.0], "temperature_2m_min": [-5.0],
            "precipitation_probability_max": [None], "precipitation_sum": [0.0],
            "sunrise": ["2026-12-28T07:00"], "sunset": ["2026-12-28T17:00"],
            "uv_index_max": [1.0],
        },
        "hourly": {
            "time": ["2026-12-28T16:00"], "weather_code": [0],
            "temperature_2m": [1.0], "precipitation_probability": [None],
            "wind_speed_10m": [5.0],
        },
    }


class FallbackRegressionTest(unittest.TestCase):
    """Regressions for the default-location fallback paths.

    These deliberately do not mock _open_meteo wholesale: that is how the
    empty-city bug slipped through the routing tests.
    """

    def setUp(self):
        self.loc = weather.LocationConfig(
            name="示例市", short="示例市", aliases=["示例城"], label="中国 某省 示例市",
            latitude=39.9042, longitude=116.4074, weather_cn_code="101010100",
        )
        self._orig_jsonget = weather._jsonget
        self._orig_cn = weather.weather_china
        self.calls = []

        def fake_jsonget(url, timeout=8.0, **params):
            self.calls.append((url, params))
            if "air-quality" in url:
                return {"current": {"us_aqi": None, "pm2_5": 3.0, "pm10": 5.0}}
            return _fake_forecast()

        weather._jsonget = fake_jsonget

    def tearDown(self):
        weather._jsonget = self._orig_jsonget
        weather.weather_china = self._orig_cn

    def test_empty_city_default_coords_without_china_weather(self):
        settings = weather.WeatherSettings(
            default_location=self.loc, prefer_china_weather=False
        )
        text = weather.get_weather("", "", "", "", settings)
        self.assertIn("示例市", text)
        forecast = [params for url, params in self.calls if "forecast" in url]
        self.assertEqual(forecast[0]["latitude"], 39.9042)
        self.assertEqual(forecast[0]["longitude"], 116.4074)
        self.assertIn("降水未知", text)
        self.assertNotIn("None%", text)

    def test_empty_city_china_weather_failure_falls_back(self):
        def boom(loc, settings):
            raise weather.WeatherError("CN down")

        weather.weather_china = boom
        settings = weather.WeatherSettings(default_location=self.loc)
        text = weather.get_weather("", "", "", "", settings)
        self.assertIn("Open-Meteo", text)

    def test_far_coordinates_ignore_fallback_switch(self):
        weather.weather_china = lambda loc, st: "CN"
        settings = weather.WeatherSettings(
            default_location=self.loc, open_meteo_fallback=False
        )
        text = weather.get_weather("示例市", "", "31.23", "121.47", settings)
        self.assertNotEqual(text, "CN")
        self.assertIn("Open-Meteo", text)

    def test_invalid_coordinates_error_even_without_fallback(self):
        weather.weather_china = lambda loc, st: "CN"
        settings = weather.WeatherSettings(
            default_location=self.loc, open_meteo_fallback=False
        )
        with self.assertRaises(weather.WeatherError):
            weather.get_weather("示例市", "", "abc", "121.47", settings)
        with self.assertRaises(weather.WeatherError):
            weather.get_weather("示例市", "", "999", "121.47", settings)
        with self.assertRaises(weather.WeatherError):
            weather.get_weather("北京", "", "39.9", "", settings)

    def test_region_autonomous_region_names(self):
        self.assertEqual(weather._normalize_region("内蒙古自治区"), "内蒙古")
        self.assertEqual(weather._normalize_region("广西壮族自治区"), "广西")
        self.assertEqual(weather._normalize_region("新疆维吾尔自治区"), "新疆")
        self.assertEqual(weather._normalize_region("广东省"), "广东")

    def test_region_filter_matches_autonomous_region(self):
        def fake_jsonget(url, timeout=8.0, **params):
            if "geocoding" in url:
                return {"results": [{
                    "name": "呼和浩特", "country": "中国", "admin1": "内蒙古",
                    "latitude": 40.84, "longitude": 111.75,
                }]}
            if "air-quality" in url:
                return {"current": {}}
            return _fake_forecast()

        weather._jsonget = fake_jsonget
        text = weather._open_meteo(
            "呼和浩特", "内蒙古自治区", "", "", weather.WeatherSettings(), None
        )
        self.assertIn("呼和浩特", text)

    def test_config_whitespace_still_matches_default(self):
        loc = weather.LocationConfig(name=" 示例市 ", aliases=[" 示例城 "])
        self.assertIs(weather._match_default("示例市", loc), loc)
        self.assertIs(weather._match_default("示例城", loc), loc)

    def test_format_cleans_upstream_fields_and_zero_aqi(self):
        text = weather.format_china_weather(
            "示例市",
            {"weather": "晴\n第二行", "temp": "-5", "WS": "2级", "aqi": 0},
            {}, [], [], [],
        )
        self.assertIn("当前实况: 晴 第二行 -5°C 2级 AQI 0", text)
        self.assertNotIn("/2级", text)


if __name__ == "__main__":
    unittest.main()
