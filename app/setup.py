from setuptools import setup
setup(
    app=["run.py"],
    name="Dựng Clip",
    options={"py2app": {
        "iconfile": "DungClip.icns",
        "plist": {"CFBundleName": "Dựng Clip", "CFBundleDisplayName": "Dựng Clip",
                  "CFBundleIdentifier": "local.dungclip.app", "CFBundleShortVersionString": "1.0",
                  "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "13.0",
                  "LSEnvironment": {"PYTHONUTF8": "1", "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}},
    }},
    setup_requires=["py2app"],
)
