# Claude Instructions

## Important Development Guidelines
- If you encounter existing behavior that does not make sense, DO NOT work around it or bypass it
- Instead, investigate thoroughly and query the user about the intended behavior
- Much work has gone into existing functionality - respect and understand it before making changes

## Test Framework Sessions
When working on the testing framework:
- Do not modify Rust code or project files at all
- Always ask at start of session whether this is for test framework or Rust project work
- All test framework work should go in the `test-framework/` directory
- Use `python3` instead of `python` for all Python commands