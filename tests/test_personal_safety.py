import unittest

from app.aligenie_personal import PersonalCommand, parse_personal_command


class PersonalSafetyTests(unittest.TestCase):
    def assertParses(self, expected, *utterances):
        for phrase in utterances:
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_personal_command(phrase), expected)

    def test_short_off_commands_never_start_a_device(self):
        self.assertParses(
            PersonalCommand("aupu", "mode", value=0),
            "关浴霸", "关掉奥普浴霸", "关闭浴霸", "浴霸关一下", "停浴霸",
            "浴霸待机", "关暖风", "关浴霸强暖风", "关闭换气", "浴霸强暖风关掉",
        )
        self.assertParses(
            PersonalCommand("ac", "power", "主卧", False),
            "关主卧空调", "主卧空调关一下", "家庭管家，关闭主卧空调",
            "麻烦帮我把主卧室的格力空调关掉吧", "主卧空调关机", "帮忙关下主卧空调",
        )
        self.assertParses(PersonalCommand("plug", "power", value=False), "关插座", "米家智能插座3关掉")
        self.assertParses(PersonalCommand("tv", "power", value=False), "关电视", "客厅电视关机")
        self.assertParses(PersonalCommand("dreame", "stop"), "关扫地机器人", "停止扫地")

    def test_bath_heater_activation_requires_a_specific_mode(self):
        for mode, name in enumerate(("弱暖风", "强暖风", "吹风", "换气", "干燥", "杀菌除臭"), 1):
            self.assertParses(
                PersonalCommand("aupu", "mode", value=mode),
                f"打开浴霸{name}", f"浴霸{name}", f"把奥普浴霸切换到{name}模式",
            )

    def test_only_unqualified_or_dining_room_light_commands_go_to_opple(self):
        self.assertParses(
            PersonalCommand("light", "power", value=True),
            "开灯", "打开餐厅的灯", "开餐厅欧普灯", "打开欧普照明",
        )
        self.assertParses(PersonalCommand("light", "power", value=False), "关灯", "餐厅灯关一下")
        self.assertParses(
            PersonalCommand("light", "brightness", value=50),
            "餐厅灯亮度调到50%", "把欧普照明调到百分之50",
        )
        for room in ("主卧", "次卧", "小房间", "客厅", "书房", "厨房", "阳台", "浴霸", "空调"):
            for verb in ("开", "关闭"):
                with self.subTest(room=room, verb=verb):
                    self.assertEqual(parse_personal_command(verb + room + "灯").device, "unknown")

    def test_temperature_is_exact_and_bounded(self):
        self.assertParses(
            PersonalCommand("ac", "temperature", "客厅", 25.5),
            "客厅空调调到25.5度", "把客厅空调设置为２５．５℃", "大厅空调二十五度半",
            "帮我把客厅的空调温度调成二十五点五度", "家庭管家，客厅空调25度半",
        )
        for degrees in ("15", "31", "30.5", "25.3", "255", "25.55", "25.5.5", "三十一", "二十五度六"):
            with self.subTest(degrees=degrees):
                self.assertEqual(parse_personal_command(f"客厅空调调到{degrees}度").device, "unknown")

    def test_supported_controls(self):
        self.assertParses(
            PersonalCommand("ac", "power", "客厅", True),
            "家庭管家 打开客厅空调", "天猫精灵，打开家庭管家，请帮我开一下客厅的空调！",
        )
        self.assertParses(PersonalCommand("ac", "mode", "主卧", "cool"), "主卧空调制冷", "主卧空调切换到制冷模式")
        self.assertParses(PersonalCommand("ac", "sleep", "次卧", True), "开启次卧空调的睡眠模式")
        self.assertParses(PersonalCommand("ac", "turbo", "主卧", False), "关主卧空调强劲模式")
        self.assertParses(PersonalCommand("plug", "power", value=True), "开启智能插座")
        self.assertParses(PersonalCommand("tv", "power", value=True), "打开客厅索尼电视")
        self.assertParses(PersonalCommand("tv", "mute", value=False), "取消电视静音", "电视关静音")
        self.assertParses(PersonalCommand("dreame", "start"), "让追觅开始扫地", "启动扫地机器人")
        self.assertParses(PersonalCommand("dreame", "charge"), "扫地机器人回充", "追觅回去充电")

    def test_queries_are_read_only(self):
        self.assertParses(
            PersonalCommand("ac", "status", "客厅"),
            "家庭管家 客厅空调现在多少度", "客厅空调打开了吗？", "客厅空调关着吗",
        )
        self.assertParses(PersonalCommand("aupu", "status"), "浴霸开启了吗", "浴霸现在是什么状态")
        self.assertParses(PersonalCommand("dreame", "status"), "扫地机器人在回充吗")

    def test_unclear_or_conflicting_commands_do_not_control_devices(self):
        for phrase in (
            None, ["打开客厅空调"], {"query": "关浴霸"}, "", "家庭管家", "客厅", "打开空调",
            "把空调调到25度", "主卧空调", "打开主卧", "打开浴霸", "浴霸", "暖风", "浴霸打开暖风",
            "家庭管家 打开浴霸灯", "电视", "扫地机器人", "插座", "灯", "卧室空调制冷",
            "不要开浴霸强暖风", "别打开客厅空调", "不用关闭主卧空调", "不要开灯", "电视别开",
            "主卧空调开关", "先开再关插座", "浴霸关闭后强暖风", "主卧次卧空调开",
            "打开电视和空调", "打开插座和餐厅灯", "客厅空调关机调到25度", "关灯50%",
            "30分钟后打开浴霸", "客厅空调30分钟后关闭", "关闭客厅空调制冷模式",
        ):
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_personal_command(phrase).device, "unknown")
