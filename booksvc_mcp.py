#!/usr/bin/env python3
"""Совместимость: старый путь запуска MCP-сервера.

Раньше сервер лежал отдельным файлом `booksvc_mcp.py`; теперь он внутри пакета
(`python3 -m booksvc.mcp`) и не требует установки пакета `mcp`.
Этот файл оставлен, чтобы прежние настройки клиентов продолжали работать.
"""
import sys

from booksvc.mcp import main

if __name__ == "__main__":
    sys.exit(main())
