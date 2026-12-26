"""Compile a checked LightFlow layout into a small native inference profile."""

import argparse
from pathlib import Path

from spatial.layout import load_layout
from spatial.projection import Camera


def header(layout):
    room = load_layout(layout)
    if room.channels > 6 or "quad" not in room.config:
        raise ValueError("单板最多 6 路，必须先填写四角标定")

    def nums(xs):
        return ", ".join(map(str, xs))

    sites = (
        sorted(range(len(room.points)), key=lambda k: room.points[k][::-1])
        if room.config.get("mode") == "connected"
        else range(len(room.points))
    )
    return f"""#pragma once
#define LF_LAYOUT "{room.fingerprint}"
#define LF_SITES {len(room.points)}
#define LF_ZONES {room.n}
#define LF_CHANNELS {room.channels}
#define LF_BOTTOM {int(room.anchor=="bottom")}
#define LF_EXPLICIT {int(room.explicit)}
static const double lf_width={room.width},lf_depth={room.depth};
static const double reverse_matrix[9]={{{nums(Camera(room).reverse)}}};
static const double lamp_x[]={{{nums(room.points[k][0] for k in sites)}}};
static const double lamp_y[]={{{nums(room.points[k][1] for k in sites)}}};
static const int lamp_zone[]={{{nums(room.zones[k] for k in sites)}}};
static const int channel_zone[]={{{nums(room.mapping)}}};
"""


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("layout", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    content = header(args.layout)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(content, encoding="ascii")
