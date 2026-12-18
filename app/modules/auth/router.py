from fastapi import APIRouter, Request, Response

from app.db.unit_of_work import WorkSession
from app.modules.auth.dependencies import CurrentIdentity
from app.modules.auth.rate_limit import allow_attempt
from app.modules.auth.schemas import LoginInput, PasswordInput, TokenInput, TokenPair
from app.modules.auth.service import AuthService
from app.modules.users.schemas import UserView
from app.schemas.responses import SuccessResponse
from app.shared.constants import (
    HTTP_CACHE_CONTROL_HEADER,
    HTTP_CACHE_CONTROL_NO_STORE,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def no_cache(response: Response) -> None:
    """Prevent caching of sensitive authentication responses."""

    response.headers[HTTP_CACHE_CONTROL_HEADER] = HTTP_CACHE_CONTROL_NO_STORE


@router.post("/login", response_model=SuccessResponse[TokenPair])
async def login(
    payload: LoginInput, request: Request, response: Response, session: WorkSession
) -> SuccessResponse[TokenPair]:
    allow_attempt(request)
    no_cache(response)
    return SuccessResponse.create(
        await AuthService(session).login(
            payload.email, payload.password.get_secret_value()
        )
    )


@router.post("/refresh", response_model=SuccessResponse[TokenPair])
async def refresh(
    payload: TokenInput, request: Request, response: Response, session: WorkSession
) -> SuccessResponse[TokenPair]:
    allow_attempt(request)
    no_cache(response)
    return SuccessResponse.create(
        await AuthService(session).refresh(payload.token.get_secret_value())
    )


@router.get("/me", response_model=SuccessResponse[UserView])
async def me(identity: CurrentIdentity) -> SuccessResponse[UserView]:
    return SuccessResponse.create(UserView.model_validate(identity.user))


@router.post("/activate")
async def activate(
    payload: PasswordInput, request: Request, session: WorkSession
) -> SuccessResponse[str]:
    allow_attempt(request)
    await AuthService(session).redeem(
        payload.token.get_secret_value(), payload.password.get_secret_value(), "invite"
    )
    return SuccessResponse.create("Account activated")


@router.post("/reset-password")
async def reset(
    payload: PasswordInput, request: Request, session: WorkSession
) -> SuccessResponse[str]:
    allow_attempt(request)
    await AuthService(session).redeem(
        payload.token.get_secret_value(), payload.password.get_secret_value(), "reset"
    )
    return SuccessResponse.create("Password reset")


@router.post("/logout")
async def logout(
    identity: CurrentIdentity, session: WorkSession
) -> SuccessResponse[str]:
    await AuthService(session).logout(identity.session)
    return SuccessResponse.create("Session revoked")
