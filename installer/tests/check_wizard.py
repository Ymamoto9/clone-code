"""Проверка кнопок мастера Windows. Установка, сеть и данные ПК имитируются."""
import argparse
import ctypes
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

from test_installer import fake_hw
import installer as gui


def widgets(parent):
    for w in parent.winfo_children():
        yield w
        yield from widgets(w)


def check(screens, advanced=False):
    root = tk.Tk()
    root.geometry("+0+0")
    failures = []
    root.report_callback_exception = lambda typ, err, tb: failures.append(err)
    app = gui.SetupApp(root, advanced=advanced)
    root.geometry("1000x760+0+0")
    root.attributes("-alpha", 0)
    root.update()

    def update():
        root.update()
        if failures:
            raise failures[0]

    def click(button):
        button.invoke()
        update()

    def find(parent, title):
        return next(w for w in widgets(parent) if "text" in w.keys() and w.cget("text") == title)

    def shot(name):
        update()
        assert app.btn_next.winfo_ismapped()
        if screens:
            from PIL import ImageGrab
            folder = Path(screens)
            folder.mkdir(exist_ok=True, parents=True)
            pic = ImageGrab.grab(window=root.winfo_id())
            pic.save(folder / ("installer-" + name + ".png"))

    def wait(test):
        end = time.monotonic() + 4
        while not test():
            update()
            assert time.monotonic() < end
            time.sleep(.02)

    try:
        wait(lambda: app.hw is not None)
        if not advanced:
            root.geometry("860x600")
            shot("studio-start")
            assert sum(w.winfo_ismapped() for w in app.step_labels) == 6
            assert not hasattr(app, "start_cards")
            click(app.btn_next)
            click(app.btn_next)
            with patch.object(gui.core, "free_gb", return_value=.1):
                click(app.btn_next)
                assert app.idx == gui.IDX_PATHS
            click(app.btn_next)
            assert app.idx == gui.IDX_REVIEW
            assert app.plan["order"] == ["uv"] and not app.plan["features"]
            shot("studio-review")
            click(app.btn_back)
            assert app.idx == gui.IDX_PATHS
            click(app.btn_next)
            with patch.object(gui.tasks, "probe", return_value={"status": 200}) as probe:
                click(app._footer_extra[0])
                wait(lambda: not app.probing)
                probe.assert_called_once_with(gui.catalog.item("uv")["url"], timeout=8)
            with patch.object(gui, "Installer") as backend:
                backend.return_value.run.side_effect = [gui.tasks.Cancelled(),
                    {"seconds": 2, "warnings": [], "downloaded_gb": .01, "skipped": 0}]
                click(app.btn_next)
                wait(lambda: app.retry)
                click(app.btn_back)
                assert app.idx == gui.IDX_PATHS
                click(app.btn_next)
                click(app.btn_next)
                wait(lambda: app.idx == gui.IDX_FIN)
                assert all(call.args[0]["order"] == ["uv"] for call in backend.call_args_list)
                shot("studio-finish")
            print("OK: 6 шагов, без моделей и HF, возврат, нехватка места и повтор")
            return
        shot("welcome")
        click(app.start_cards["art"][1])
        click(app.btn_next)
        click(app.btn_next)
        click(app.btn_next)
        assert app.plan["models"] == {"qwen3_4b", "animagine"}
        for _ in range(3):
            click(app.btn_back)
        click(app.start_cards["lite"][1])
        click(app.btn_next)
        shot("hardware")
        click(app.btn_next)
        shot("paths")
        click(app.btn_next)
        assert app.idx == gui.IDX_SEL, app.hint["text"]
        assert len(app.plan["models"]) == 1 and "image" not in app.plan["features"]
        click(app.local_toggle)
        assert not app.plan["models"] and app.plan["order"] == ["uv"]
        click(app.btn_next)
        assert not app.plan["brain"]
        click(app.btn_back)
        click(find(app.p_sel, "Подобрать для ПК"))
        shot("setups")
        with patch.object(gui.core, "free_gb", return_value=.1):
            click(app.btn_next)
            assert app.idx == gui.IDX_SEL and "не хватает" in app.hint["text"]
        click(find(app.sel_inner, "Выбрать"))
        for key in gui.SECTIONS:
            click(app.sections[key])
            if key == "base":
                shot("models")
        click(app.sections["base"])
        click(find(app.p_sel, "Совместимые"))
        click(app.sections["extra"])
        app.V["extra"]["telegram"].set(True)
        app._sel_changed()
        click(find(app.sel_inner, "Запускать бота при входе в Windows"))
        shot("features")
        click(app.sections["image"])
        shot("image")
        click(find(app.sel_inner, "уже установлен:"))
        click(app.btn_next)
        assert app.idx == gui.IDX_SEL and "ComfyUI" in app.hint["text"]
        with tempfile.TemporaryDirectory() as d:
            for file in ("ComfyUI/main.py", "python_embeded/python.exe"):
                (Path(d)/file).parent.mkdir()
                (Path(d)/file).touch()
            with patch("tkinter.filedialog.askdirectory", return_value=d):
                click(find(app.sel_inner, "Обзор…"))
            assert app.plan["comfy_existing"]
            click(app.btn_next)
            assert app.idx == gui.IDX_REVIEW
            assert find(app.review, "Для загрузки Ideogram нужен доступ")
            click(find(app.review, "Изменить"))
            assert app.section == "image"
            click(find(app.sel_inner, "скачать portable"))
        app._apply_setup("mainstream")
        click(app.btn_next)
        assert app.idx == gui.IDX_REVIEW and not app.plan["tg_token"]
        shot("review")
        click(app._footer_extra[0])
        wait(lambda: not app.probing)
        assert "доступен" in app.network_status["text"]
        with patch.object(gui, "Installer") as backend:
            def simulate():
                app.q.put(("step", "Модели изображений", 5, 7))
                app.q.put(("item", "Animagine XL 4.0", 6500000000))
                app.q.put(("progress", 2600000000, 6500000000, 25000000, False))
                time.sleep(.45)
                raise gui.tasks.Cancelled()

            result = {"seconds": 120, "warnings": [], "downloaded_gb": 1, "skipped": 0}
            backend.return_value.run.side_effect = simulate
            backend.return_value.current_item = "llm_fast"
            click(app.btn_next)
            wait(lambda: app.pb_item["value"] == 40)
            shot("progress")
            wait(lambda: app.retry)
            assert app.pick_model.winfo_ismapped()
            with patch.object(gui.webbrowser, "open") as browser, \
                    patch("tkinter.filedialog.askopenfilename", return_value="qwen.gguf"):
                click(app.browser_download)
                browser.assert_called_once_with(app.plan["items"]["llm_fast"]["url"])
                click(app.pick_model)
            backend.return_value.run.side_effect = [gui.tasks.Cancelled(), result]
            click(app.btn_next)
            assert backend.call_args.kwargs["options"]["local_files"] == {"llm_fast": "qwen.gguf"}
            wait(lambda: app.retry)
            assert app.btn_back["state"] == "normal"
            click(app.btn_back)
            assert app.idx == gui.IDX_SEL
            click(app.btn_next)
            click(app.btn_next)
            wait(lambda: app.idx == gui.IDX_FIN)
            shot("finish")
            click(find(app.p_fin, "Запустить Clone Code"))
            assert app.btn_next["text"] == "Закрыть"
        root.geometry("860x600")
        app.show(gui.IDX_SEL)
        click(app.sections["video"])
        shot("compact")
        assert app.fit_title.winfo_ismapped() and app.fit_box.winfo_height() > 50
        assert app.sel_canvas.winfo_height() > 80
        app._apply_setup("office")
        click(app.btn_next)
        assert "image" not in app.plan["features"]
        assert app.idx == gui.IDX_REVIEW
        print("OK: 7 шагов, 6 вкладок, ComfyUI, Telegram, возврат, локальная студия")
    finally:
        for callback in root.tk.splitlist(root.tk.call("after", "info")):
            root.after_cancel(callback)
        root.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens")
    args = parser.parse_args()
    with patch.object(gui.reports, "consent"), patch.object(gui.reports, "retry"), patch.object(gui.hwmod, "detect", return_value=fake_hw()), \
         patch.object(gui.core, "default_paths", return_value=dict(install_dir=r"C:\CloneCode",
                      models_dir=r"C:\CloneCode\models", data_dir=r"D:\CloneCode\Data")), \
         patch.object(gui.core, "free_gb", return_value=500), \
         patch.object(gui, "_existing_config", return_value=None), \
         patch.object(gui.tasks, "probe", return_value={"status": 200}):
        check(args.screens)
        check(args.screens, advanced=True)
