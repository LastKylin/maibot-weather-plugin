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
            name="示例旗",
            short="示例旗",
            aliases=["伊旗", "示例旗"],
            label="中国 内蒙古 鄂尔多斯市 示例旗",
            latitude=39.5644,
            longitude=109.7481,
            weather_cn_code="101080711",
        )
        self.settings = weather.WeatherSettings(default_location=self.loc)

    def test_empty_city_uses_default(self):
        self.assertIs(weather._match_default("", self.loc), self.loc)

    def test_exact_alias_matches(self):
        self.assertIs(weather._match_default("伊旗", self.loc), self.loc)
        self.assertIs(weather._match_default("示例旗", self.loc), self.loc)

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
            "示例旗",
            {"weather": "晴", "temp": "-5", "WD": "东南风", "WS": "2级", "SD": "44%", "aqi": "58"},
            {"ct_hint": "寒冷", "gm_hint": "易发"},
            [{"title": "寒潮蓝色预警"}],
            ["23日（今天） 多云 -1/-18℃"],
            ["周三（30日） 阴转多云 -5/-15℃"],
        )
        self.assertIn("示例旗 | 中国天气网 weather.com.cn 实况", text)
        self.assertIn("当前实况: 晴 -5°C 东南风/2级 湿度44% AQI 58", text)
        self.assertIn("预警: 寒潮蓝色预警", text)
        self.assertIn("生活指数: 穿衣寒冷；感冒易发", text)
        self.assertIn("未来7天: 23日（今天） 多云 -1/-18℃", text)
        self.assertIn("8-15天趋势: 周三（30日） 阴转多云 -5/-15℃", text)
        self.assertIn("来源 中国天气网", text)


class RoutingTest(unittest.TestCase):
    def setUp(self):
        self.loc = weather.LocationConfig(
            name="示例旗", short="示例旗", aliases=["伊旗"], label="示例旗",
            latitude=39.5644, longitude=109.7481, weather_cn_code="101080711",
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
        self.assertEqual(weather.get_weather("伊旗", "", "", "", self.settings), "CN")

    def test_empty_city_uses_china_weather(self):
        self.assertEqual(weather.get_weather("", "", "", "", self.settings), "CN")

    def test_matching_coordinates_use_china_weather(self):
        self.assertEqual(
            weather.get_weather("示例旗", "", "39.5644", "109.7481", self.settings), "CN"
        )

    def test_other_city_uses_open_meteo(self):
        self.assertEqual(weather.get_weather("北京", "", "", "", self.settings), "OM")

    def test_other_coordinates_use_open_meteo(self):
        self.assertEqual(
            weather.get_weather("示例旗", "", "31.23", "121.47", self.settings), "OM"
        )


if __name__ == "__main__":
    unittest.main()
