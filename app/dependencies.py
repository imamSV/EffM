from fastapi import Depends, HTTPException, Header
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.database import get_db
from app.models import Session, User



async def get_token(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid token")
    return authorization.split(" ")[1]


async def get_current_user(token: str = Depends(get_token), db: AsyncSession = Depends(get_db)):
    stmt = select(Session).where(Session.token == token)
    result = await db.execute(stmt)
    session_obj = result.scalar_one_or_none()

    if not session_obj:
        raise HTTPException(status_code=401, detail="Invalid session (401)")

    stmt_user = select(User).where(User.id == session_obj.user_id)
    result_user = await db.execute(stmt_user)
    user = result_user.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User is inactive or deleted (401)")

    return user


class RequirePermission:
    def __init__(self, resource: str, action: str):
        self.resource = resource
        self.action = action

    async def __call__(self, user: User = Depends(get_current_user)):
        has_permission = any(
            p.resource == self.resource and p.action == self.action
            for p in user.role.permissions
        )
        if not has_permission:
            raise HTTPException(status_code=403, detail=f"Forbidden: need {self.action} on {self.resource} (403)")
        return user