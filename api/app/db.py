from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from app.cfg import DB_URL


def norm_db_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


engine_url = norm_db_url(DB_URL) if DB_URL else "sqlite:///./local.db"
eng_args = {"pool_pre_ping": True}

if engine_url.startswith("sqlite"):
    eng_args["connect_args"] = {"check_same_thread": False}
else:
    eng_args["pool_size"] = 5
    eng_args["max_overflow"] = 5

engine = create_engine(engine_url, **eng_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
