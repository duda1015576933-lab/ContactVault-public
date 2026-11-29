# Backend coverage single entry: forwards to the quality gate with the fixed
# backend\ + --cov=app scope, so every document quotes the same numbers.
param()
& "$PSScriptRoot\quality-gate.ps1" -CoverageOnly -SkipStability