"""MaiBot 插件：中国天气网优先的 weather_forecast 工具。

启用本插件时会通过 ``tool.manage_builtin_blocks`` 能力禁用 MaiBot 内置的
``weather_forecast`` 工具，并由本插件注册同名工具接管，避免模型在两个同名工具
之间混淆。停用/卸载插件时撤销该禁用规则，内置工具自动恢复。
"""

from __future__ import annotations

import asyncio
from typing import Any, ClassVar, List, Optional, Type

from maibot_sdk import Field, MaiBotPlugin, PluginConfigBase, Tool
from maibot_sdk.types import ToolParameterInfo, ToolParamType

from .weather import (
    LocationConfig,
    SOURCE_PREFIX,
    WeatherError,
    WeatherSettings,
    get_weather,
)

PLUGIN_ID = "lastkylin.weather-forecast"
BLOCK_RULE_ID = "weather-forecast-builtin-block"
TOOL_NAME = "weather_forecast"


class PluginSection(PluginConfigBase):
    """插件基础配置。"""

    __ui_label__ = "插件"
    __ui_order__ = 0

    enabled: bool = Field(default=True, description="启用插件（会禁用内置 weather_forecast 并注册本插件工具）")
    config_version: str = Field(default="0.1.0", description="配置版本", json_schema_extra={"hidden": True})


class DefaultLocationSection(PluginConfigBase):
    """默认地点配置：命中时优先使用中国天气网。"""

    __ui_label__ = "默认地点"
    __ui_order__ = 1

    name: str = Field(default="", description="默认地点全名（例如：某某旗）")
    short: str = Field(default="", description="默认地点短名")
    aliases: List[str] = Field(
        default_factory=list,
        description="默认地点的别名列表；city 与之精确匹配时按默认地点处理",
    )
    label: str = Field(default="", description="输出中显示的地点标签（留空时用 name）")
    latitude: Optional[float] = Field(default=None, ge=-90, le=90, description="默认地点纬度（可选）")
    longitude: Optional[float] = Field(default=None, ge=-180, le=180, description="默认地点经度（可选）")
    weather_cn_code: str = Field(
        default="",
        description="中国天气网区划码（9 位，101 开头，例如 101010100）；留空则不使用中国天气网",
    )


class SourceSection(PluginConfigBase):
    """数据源配置。"""

    __ui_label__ = "数据源"
    __ui_order__ = 2

    prefer_china_weather: bool = Field(default=True, description="默认地点优先使用中国天气网")
    open_meteo_fallback: bool = Field(default=True, description="中国天气网失败或其他城市时回退 Open-Meteo")
    include_15d: bool = Field(default=True, description="包含 8-15 天趋势（中国天气网）")
    include_life_indices: bool = Field(default=True, description="包含生活指数（中国天气网）")
    timeout_seconds: int = Field(default=8, ge=2, le=20, description="单个 HTTP 请求超时（秒）")


class Settings(PluginConfigBase):
    """插件完整配置。"""

    plugin: PluginSection = Field(default_factory=PluginSection)
    default_location: DefaultLocationSection = Field(default_factory=DefaultLocationSection)
    sources: SourceSection = Field(default_factory=SourceSection)


class WeatherForecastPlugin(MaiBotPlugin):
    """中国天气网优先的天气查询工具插件。"""

    config_model: ClassVar[Optional[Type[PluginConfigBase]]] = Settings

    def _weather_settings(self) -> WeatherSettings:
        loc = self.config.default_location

        def _text(value: Any) -> str:
            return " ".join(str(value or "").split())

        return WeatherSettings(
            default_location=LocationConfig(
                name=_text(loc.name),
                short=_text(loc.short),
                aliases=[_text(alias) for alias in (loc.aliases or []) if _text(alias)],
                label=_text(loc.label),
                latitude=loc.latitude,
                longitude=loc.longitude,
                weather_cn_code=str(loc.weather_cn_code or "").strip(),
            ),
            prefer_china_weather=bool(self.config.sources.prefer_china_weather),
            open_meteo_fallback=bool(self.config.sources.open_meteo_fallback),
            include_15d=bool(self.config.sources.include_15d),
            include_life_indices=bool(self.config.sources.include_life_indices),
            timeout_seconds=float(self.config.sources.timeout_seconds),
        )

    async def _activate(self) -> None:
        try:
            await self.ctx.tool.set_builtin_tool_block_rule(
                BLOCK_RULE_ID, scope="global", tool_names=[TOOL_NAME]
            )
            self.ctx.logger.info("已禁用内置 %s，由本插件提供同名工具", TOOL_NAME)
        except Exception as error:  # noqa: BLE001 - 禁用失败时仍注册工具，避免整插件不可用
            text = str(error)
            if "内置工具" in text or "unknown builtin" in text.lower():
                self.ctx.logger.info("内置 %s 已不存在，无需禁用", TOOL_NAME)
            else:
                self.ctx.logger.warning("禁用内置 %s 失败（可能出现同名工具）: %s", TOOL_NAME, error)

    async def _deactivate(self) -> None:
        try:
            await self.ctx.tool.remove_builtin_tool_block_rule(BLOCK_RULE_ID)
        except Exception as error:  # noqa: BLE001 - 卸载阶段不能因清理失败中断
            # Still log it: a stale block rule would keep the builtin tool
            # disabled after this plugin is gone, which is hard to diagnose.
            try:
                self.ctx.logger.warning("撤销内置 %s 禁用规则失败: %s", TOOL_NAME, error)
            except Exception:  # noqa: BLE001 - 日志本身不可用时只能放弃
                pass

    async def on_load(self) -> None:
        if self.config.plugin.enabled:
            await self._activate()

    async def on_unload(self) -> None:
        await self._deactivate()

    async def on_config_update(self, scope: str, config_data: dict[str, Any], version: str) -> None:
        del version
        if scope != "self":
            return
        await self._deactivate()
        self.set_plugin_config(config_data)
        if self.config.plugin.enabled:
            await self._activate()

    @Tool(
        TOOL_NAME,
        description=(
            "查询天气、气温、降水与未来预报。默认地点可省略 city；也可传 city/region 或精确 latitude/longitude。"
            "默认地点使用中国天气网（实况、7天、8-15天、生活指数、AQI），其他城市回退 Open-Meteo。"
            "将结果、时间与来源转述给 reply，勿虚构。"
        ),
        parameters=[
            ToolParameterInfo(
                name="city",
                param_type=ToolParamType.STRING,
                description="城市或区县名称，例如杭州；留空使用默认地点",
                required=False,
            ),
            ToolParameterInfo(
                name="region",
                param_type=ToolParamType.STRING,
                description="可选，省或国家，用于消歧",
                required=False,
            ),
            ToolParameterInfo(
                name="latitude",
                param_type=ToolParamType.STRING,
                description="可选，十进制纬度；仅在已知精确坐标时填写",
                required=False,
            ),
            ToolParameterInfo(
                name="longitude",
                param_type=ToolParamType.STRING,
                description="可选，十进制经度；仅在已知精确坐标时填写",
                required=False,
            ),
        ],
    )
    async def weather_forecast(self, **kwargs: Any) -> dict[str, Any]:
        """查询天气并返回可直接交给模型的文本。"""

        if not self.config.plugin.enabled:
            return {"success": False, "error": "天气预报插件已在配置中禁用，勿编造天气结果。"}
        city = "" if kwargs.get("city") is None else str(kwargs.get("city"))
        region = "" if kwargs.get("region") is None else str(kwargs.get("region"))
        latitude = "" if kwargs.get("latitude") is None else str(kwargs.get("latitude"))
        longitude = "" if kwargs.get("longitude") is None else str(kwargs.get("longitude"))
        settings = self._weather_settings()
        try:
            text = await asyncio.to_thread(get_weather, city, region, latitude, longitude, settings)
        except WeatherError as error:
            return {"success": False, "error": str(error)}
        except Exception as error:  # noqa: BLE001 - 工具失败必须转成模型可读的失败结果
            self.ctx.logger.error("weather_forecast 查询失败: %s", error)
            return {"success": False, "error": "查询暂未成功，请核对输入或稍后重试，勿编造结果。"}
        return {"success": True, "content": SOURCE_PREFIX + text}


def create_plugin() -> WeatherForecastPlugin:
    """创建插件实例。"""

    return WeatherForecastPlugin()
