@echo off
chcp 65001 >nul
title Live events
node "%~dp0bridge.mjs"
pause
