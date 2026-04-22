from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from contextlib import asynccontextmanager
from fastapi.security import APIKeyHeader
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi

from app.database import engine, Base, get_db, async_session
from app.models import User, Role, Permission, Session
from app.schemas import UserCreate, UserLogin, UserUpdate
from app.security import get_password_hash, verify_password
from app.dependencies import get_current_user, RequirePermission, get_token


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session() as db:
        admin_role = await db.scalar(select(Role).where(Role.name == "admin"))
        if not admin_role:
            user_role = Role(name="user")
            admin_role = Role(name="admin")
            db.add_all([user_role, admin_role])

            perm_read_profile = Permission(resource="profile", action="read")
            perm_update_profile = Permission(resource="profile", action="update")
            perm_admin_panel = Permission(resource="admin_panel", action="access")

            user_role.permissions = [perm_read_profile, perm_update_profile]
            admin_role.permissions = [perm_read_profile, perm_update_profile, perm_admin_panel]

            await db.commit()
    yield

api_key_scheme = APIKeyHeader(name="Authorization")

app = FastAPI(
    lifespan=lifespan,
    title="Auth & RBAC API",
    swagger_ui_parameters={"persistAuthorization": True}
)

def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    openapi_schema = get_openapi(
        title=app.title,
        version="0.1.0",
        description="Система аутентификации с RBAC",
        routes=app.routes,
    )
    openapi_schema["components"]["securitySchemes"] = {
        "ApiKeyAuth": {
            "type": "apiKey",
            "in": "header",
            "name": "Authorization",
        }
    }
    openapi_schema["security"] = [{"ApiKeyAuth": []}]
    app.openapi_schema = openapi_schema
    return app.openapi_schema

app.openapi = custom_openapi

@app.post("/auth/register")
async def register(user_data: UserCreate, db: AsyncSession = Depends(get_db)):
    if user_data.password != user_data.password_repeat:
        raise HTTPException(status_code=400, detail="Passwords do not match")

    existing_user = await db.scalar(select(User).where(User.email == user_data.email))
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")

    user_role = await db.scalar(select(Role).where(Role.name == "user"))

    new_user = User(
        first_name=user_data.first_name,
        last_name=user_data.last_name,
        patronymic=user_data.patronymic,
        email=user_data.email,
        hashed_password=get_password_hash(user_data.password),
        role_id=user_role.id
    )
    db.add(new_user)
    await db.commit()
    return {"message": "User registered successfully"}


@app.post("/auth/login")
async def login(credentials: UserLogin, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User).where(User.email == credentials.email))
    if not user or not verify_password(credentials.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    if not user.is_active:
        raise HTTPException(status_code=401, detail="Account is disabled")

    session = Session(user_id=user.id)
    db.add(session)
    await db.commit()
    return {"access_token": session.token, "token_type": "bearer"}


@app.post("/auth/logout")
async def logout(token: str = Depends(get_token), db: AsyncSession = Depends(get_db)):
    session = await db.scalar(select(Session).where(Session.token == token))
    if session:
        await db.delete(session)
        await db.commit()
    return {"message": "Logged out successfully"}


@app.put("/users/me", dependencies=[Depends(RequirePermission("profile", "update"))])
async def update_profile(
        update_data: UserUpdate,
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    if update_data.first_name is not None: user.first_name = update_data.first_name
    if update_data.last_name is not None: user.last_name = update_data.last_name
    if update_data.patronymic is not None: user.patronymic = update_data.patronymic
    await db.commit()
    return {"message": "Profile updated"}


@app.delete("/users/me", dependencies=[Depends(RequirePermission("profile", "update"))])
async def delete_account(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)
):
    user.is_active = False
    await db.execute(delete(Session).where(Session.user_id == user.id))
    await db.commit()
    return {"message": "Account soft-deleted and logged out"}


@app.get("/admin/dashboard", dependencies=[Depends(RequirePermission("admin_panel", "access"))])
async def admin_dashboard():
    return {"message": "Welcome to the secret admin dashboard"}

@app.get("/docs", include_in_schema=False)
async def get_documentation():
    return get_swagger_ui_html(openapi_url="/openapi.json", title="docs")