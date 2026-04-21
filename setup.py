from setuptools import find_packages, setup

setup(
    name="manus-watcher",
    version="0.1.0",
    description="A Windows-first local daemon that watches Manus task status and GitHub branch activity.",
    long_description=(__import__("pathlib").Path(__file__).with_name("README.md").read_text(encoding="utf-8")),
    long_description_content_type="text/markdown",
    author="Manus AI",
    license="MIT",
    python_requires=">=3.11",
    package_dir={"": "src"},
    packages=find_packages(where="src"),
    install_requires=["requests>=2.31.0"],
    entry_points={
        "console_scripts": [
            "manus-watcher=manus_watcher.cli:main",
            "manus-reply=manus_watcher.reply:main",
        ]
    },
)
