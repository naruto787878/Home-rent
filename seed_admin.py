from app import create_app
from app.extensions import db
from app.models import User, OwnerProfile

app = create_app()
with app.app_context():
    if not User.query.filter_by(username="adi").first():
        u = User(username="adi")
        u.set_password("adi123123")
        db.session.add(u)
        print("Seeded admin: adi / adi123123")
    if not OwnerProfile.query.first():
        db.session.add(OwnerProfile(
            name="Owner",
            email="owner@example.com",
            phone="910000000000",
            address="Owner Address",
            upi_id="owner@upi"
        ))
        print("Seeded default OwnerProfile.")
    db.session.commit()
