"""Allowlisted scene adapters shared by the conversation planner and the local stage."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MODES = ("freeplay", "teaching", "experiment", "cooperation", "versus", "challenge")


@dataclass(frozen=True)
class World:
    actions: tuple[str, ...]
    targets: tuple[str, ...]
    bounds: tuple[int, int, int]
    fields: tuple[str, ...]
    rules: str
    prediction: str
    objective: str

    def card(self, sample: dict[str, Any] | None) -> dict[str, Any]:
        objective = self.objective
        if sample and sample.get("mode") in MODES:
            objective = {
                "versus": "Chủ thắng nếu quá tải làm gãy cầu trước khi 8 thùng trụ 3s. Cấm cut. Em có 2 lượt cứu.",
                "cooperation": "Cùng giữ 8 thùng trên cầu 3s, em có 2 lượt cứu.",
                "challenge": "Chủ tự giữ 10 thùng 3s, tối đa 2 lần gia cố.",
                "experiment": "So sánh peak_pct khi đổi tải.",
                "teaching": "Cho chủ kéo thùng ra mép và so sánh stress_pct.",
                "freeplay": objective,
            }[sample["mode"]]
        return {"actions": self.actions, "bounds_x_abs_y_min_max": self.bounds,
                "rules": self.rules, "predict": self.prediction, "objective": objective}


WORLDS = {
    "bridge": World(
        ("drop", "heavy_drop", "cut", "brace", "repair", "defend", "standby", *MODES),
        (*[f"crate_{i}" for i in range(1, 13)], *[f"joint_{i}" for i in range(1, 16)]),
        (265, -200, 125), ("cargo", "fallen", "broken", "sag_percent"),
        "drop +1 thùng, heavy_drop thùng ×3 ở giữa. cargo tối đa 12 kể cả fallen. "
        "cut tháo joint_N, brace gia cố vùng quanh khớp yếu nhất tối đa 2 lần, repair dựng lại từ đầu khi gãy. "
        "defend tự dời thùng, standby ngừng cứu. Đổi chế độ bằng action tên mode. Mô hình định tính.",
        "Dồn tải giữa nhịp tăng stress_pct. Từ 100% liên tục 1,5s khớp đứt. Chờ settled rồi đếm fallen.",
        "Thử dồn tải hoặc tháo khớp, quan sát thùng rơi.",
    ),
    "wrecking_ball": World(
        ("swing",), ("ball",), (240, -100, 80), ("hits", "displaced", "parked", "settled"),
        "swing thả tạ đang neo, place ball kéo theo cung rồi thả. Tâm treo (-60,-100), bán kính 180.",
        "Kéo sang trái cao hơn cho cú đập mạnh hơn. Chờ settled để đếm gạch lệch.",
        "Làm lệch ít nhất 12/24 viên gạch.",
    ),
    "orbit": World(
        ("boost", "brake", "gravity_off", "gravity_on", "rescue"), ("planet", "satellite"),
        (500, -500, 500), ("radius", "speed", "circular_speed", "radial_speed", "gravity", "crashed"),
        "R là bán kính đầu, tốc độ R/s. Cách tâm 38..500. boost/brake ±20%, rescue đặt tốc độ tròn.",
        "Tắt hút thì bay thẳng, giảm tốc tiếp tuyến thì hạ cận điểm.", "Đưa vệ tinh về quỹ đạo tròn.",
    ),
    "collision": World(
        ("launch", "heavy", "equal", "elastic", "inelastic"), ("car_a", "car_b"),
        (260, 0, 0), ("mass_a", "mass_b", "velocity_a", "velocity_b", "restitution", "collided"),
        "heavy/equal đặt xe B 3/1 kg, launch phóng A ở 3 m/s.",
        "Đàn hồi với xe B nặng hơn khiến A bật lui. Va mềm cho vận tốc chung.",
        "So sánh vận tốc hai xe sau va chạm.",
    ),
}


def measurement(scene: str, sample: dict[str, Any]) -> dict[str, Any] | None:
    fields = (*WORLDS[scene].fields, "paused", "can_undo")
    if any(type(sample.get(k)) not in (int, float, bool) or not -1e6 <= sample[k] <= 1e6 for k in fields):
        return None
    data = {k: sample[k] for k in fields}
    if scene != "bridge" or "mode" not in sample:
        return data
    for k, choices in (("mode", MODES), ("cause", ("manual", "overload", "none")),
                       ("result", ("playing", "user_win", "eris_win", "success", "failed"))):
        if sample.get(k) not in choices:
            return None
        data[k] = sample[k]
    for k, limit in (("saves", 2), ("weakest", 15), ("stress_pct", 1000), ("peak_pct", 1000),
                     ("stable_ms", 3000), ("goal", 10)):
        if type(sample.get(k)) is not int or not 0 <= sample[k] <= limit:
            return None
        data[k] = sample[k]
    for k in ("settled", "defend"):
        if type(sample.get(k)) is not bool:
            return None
        data[k] = sample[k]
    for k, limit, allowed in (("weights", 12, (1, 3)), ("braces", 2, range(1, 16))):
        values = sample.get(k)
        if not isinstance(values, list) or len(values) > limit or any(
            type(n) is not int or n not in allowed for n in values
        ):
            return None
        data[k] = values
    return data if len(data["weights"]) == data["cargo"] else None
