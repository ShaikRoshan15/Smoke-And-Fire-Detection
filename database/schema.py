import json
from datetime import datetime
from werkzeug.security import check_password_hash, generate_password_hash
from database.db import db


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(60), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    predictions = db.relationship("PredictionHistory", backref="user", cascade="all, delete-orphan")

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)


class PredictionHistory(db.Model):
    __tablename__ = "prediction_history"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    input_type = db.Column(db.String(10), nullable=False)          # Image / Video
    filename = db.Column(db.String(255), nullable=False)
    fire_severity = db.Column(db.String(30), nullable=False)
    smoke_intensity = db.Column(db.String(30), nullable=False)
    overall_risk = db.Column(db.String(30), nullable=False)
    confidence = db.Column(db.Float, nullable=False)               # percent, 0-100
    prediction_summary = db.Column(db.Text)
    shap_explanation = db.Column(db.Text)
    frames_analyzed = db.Column(db.Integer)                        # videos only
    details_json = db.Column(db.Text)                              # asset paths + per-class probabilities
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    reports = db.relationship("PredictionReport", backref="prediction", cascade="all, delete-orphan")

    @property
    def details(self):
        return json.loads(self.details_json) if self.details_json else {}


class PredictionReport(db.Model):
    __tablename__ = "prediction_reports"
    id = db.Column(db.Integer, primary_key=True)
    prediction_id = db.Column(db.Integer, db.ForeignKey("prediction_history.id"), nullable=False)
    report_filename = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
