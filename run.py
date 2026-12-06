from __future__ import annotations

import atexit

from cgapi import create_app


def main() -> None:
    app = create_app()
    cfg = app.extensions["cgapi_config"]
    job_manager = app.extensions["cgapi_jobs"]
    atexit.register(job_manager.shutdown)

    print("=" * 60)
    print(" 跑步小站 · 南京工业大学（本地复刻版）")
    print(f" 访问地址: http://{cfg.host}:{cfg.port}/")
    print(f" 数据库:   {cfg.db_path}")
    print(
        f" 规则配置: 时段校验={'开' if cfg.enforce_schedule else '关'} | "
        f"计时倍率={cfg.time_scale}x | 验证码模式={cfg.captcha_mode}"
    )
    print(" 演示账号: 2023210001 / 123456（完整场景）")
    print("           2023210002 / 123456（回退往期路线）")
    print("           2023210003 / 123456（路线检查失败）")
    print("=" * 60)

    app.run(host=cfg.host, port=cfg.port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
