import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import DBAPIError, IntegrityError, SQLAlchemyError

from . import auth, management, orders, stock

app = FastAPI(title="КофеСмена")
logger = logging.getLogger("uvicorn.error")

for router in (auth.router, orders.router, stock.router, management.router):
    app.include_router(router, prefix="/api")


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, error: RequestValidationError):
    fields = [".".join(map(str, item["loc"][1:])) for item in error.errors()]
    return JSONResponse(status_code=422, content={"detail": "Проверьте поля: " + ", ".join(fields)})


@app.exception_handler(SQLAlchemyError)
def database_error(request: Request, error: SQLAlchemyError):
    if isinstance(error, IntegrityError):
        detail = "Такая запись уже существует или нарушена связь между записями"
        return JSONResponse(status_code=409, content={"detail": detail})
    sqlstate = getattr(getattr(error, "orig", None), "sqlstate", None)
    logger.error("Ошибка базы данных при %s %s: %s (%s)", request.method, request.url.path,
                 type(error).__name__, sqlstate)
    if isinstance(error, DBAPIError) and sqlstate == "22003":
        return JSONResponse(status_code=422, content={"detail": "Количество превышает допустимое значение"})
    return JSONResponse(status_code=503, content={"detail": "База данных временно недоступна"})


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend", html=True), name="frontend")

