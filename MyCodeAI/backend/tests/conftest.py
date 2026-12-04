from backend.app.auth.security import create_access_token, hash_password
from backend.app.config.settings import get_settings
from backend.app.database.connection import SessionLocal, init_db
from backend.app.database.models import User


def get_test_auth_headers() -> dict[str, str]:
    init_db()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "test-runner").first()
        if user is None:
            user = User(
                user_id="u-test-runner",
                username="test-runner",
                password_hash=hash_password("TestPass123!"),
                role="user",
                is_active=True,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        token = create_access_token(user.user_id, get_settings())
        return {"Authorization": f"Bearer {token}"}
    finally:
        db.close()
