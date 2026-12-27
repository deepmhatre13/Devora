from app.runtime.profiles.c import C_PROFILE
from app.runtime.profiles.cpp import CPP_PROFILE
from app.runtime.profiles.html_css import HTML_CSS_PROFILE
from app.runtime.profiles.java import JAVA_PROFILE
from app.runtime.profiles.javascript import JAVASCRIPT_PROFILE
from app.runtime.profiles.nextjs import NEXTJS_PROFILE
from app.runtime.profiles.python import PYTHON_PROFILE
from app.runtime.profiles.react import REACT_PROFILE
from app.runtime.profiles.typescript import TYPESCRIPT_PROFILE

ALL_PROFILES = [
    C_PROFILE,
    CPP_PROFILE,
    JAVA_PROFILE,
    PYTHON_PROFILE,
    HTML_CSS_PROFILE,
    JAVASCRIPT_PROFILE,
    TYPESCRIPT_PROFILE,
    REACT_PROFILE,
    NEXTJS_PROFILE,
]

__all__ = [
    "ALL_PROFILES",
    "C_PROFILE",
    "CPP_PROFILE",
    "JAVA_PROFILE",
    "PYTHON_PROFILE",
    "HTML_CSS_PROFILE",
    "JAVASCRIPT_PROFILE",
    "TYPESCRIPT_PROFILE",
    "REACT_PROFILE",
    "NEXTJS_PROFILE",
]
