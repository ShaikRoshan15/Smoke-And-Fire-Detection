"""AI-Powered Wildfire and Smoke Detection System - Flask application.

Run `python models/train_model.py` once, then `python app.py`.
"""
import json
import logging
import secrets
import threading
import uuid
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from flask import (Flask, abort, flash, jsonify, render_template, request, send_file,
                   send_from_directory, session, url_for, redirect)
from sqlalchemy import or_

from config import Config
from database.db import db, init_db
from database.schema import PredictionHistory, PredictionReport, User
from services.prediction_service import (FIRE_LEVELS, RECOMMENDATIONS, RISK_LEVELS, SMOKE_LEVELS,
                                         load_predictor_or_exit)

log = logging.getLogger("wildfire")
SEV_CLASS = {"No Fire Detected": "safe", "No Smoke Detected": "safe", "Safe": "safe", "Low": "low",
             "Low Risk": "low", "Moderate": "moderate", "Medium Risk": "moderate", "High": "high",
             "High Risk": "high", "Critical": "critical", "Dense": "critical", "Critical Risk": "critical"}
def create_app(predictor=None):
    app = Flask(__name__, static_folder=None)
    app.config.from_object(Config)

    @app.get("/static/<path:filename>", endpoint="static")
    def static_file(filename):
        return send_from_directory(Path(app.root_path) / "static", filename, conditional=False)

    for d in (Config.TEMP_DIR, Config.REPORT_DIR, Config.RESULT_DIR, Config.MODEL_DIR.parent / "instance"):
        d.mkdir(parents=True, exist_ok=True)
    init_db(app)

    # The app runs in single-user mode without a sign-in flow. Keep the existing
    # non-null user_id database column populated by assigning new records to a
    # private internal guest account.
    with app.app_context():
        guest = User.query.filter_by(username="wildfire_guest").first()
        if guest is None:
            guest = User(username="wildfire_guest", email="wildfire_guest@localhost")
            guest.set_password(secrets.token_urlsafe(32))
            db.session.add(guest)
            db.session.commit()
        app.guest_user_id = guest.id

    predictor = predictor or load_predictor_or_exit()          # exits with a clear message if untrained
    app.predictor, app.shap, app.lock = predictor, None, threading.Lock()

    def shap_service():
        if app.shap is None:                                    # built lazily: keeps start-up fast
            from services.shap_service import ShapService
            app.shap = ShapService(predictor)
        return app.shap

    # ---------------------------------------------------------------- helpers
    @app.template_filter("sev")
    def sev(label):
        return SEV_CLASS.get(label, "low")

    @app.context_processor
    def inject():
        return {"csrf_token": session.setdefault("csrf", secrets.token_hex(16)),
                "FIRE_LEVELS": FIRE_LEVELS[:], "SMOKE_LEVELS": SMOKE_LEVELS[:], "RISK_LEVELS": RISK_LEVELS[:]}

    @app.before_request
    def protect_posts():
        if request.method == "POST":
            tok = request.form.get("csrf") or request.headers.get("X-CSRF-Token")
            if not tok or tok != session.get("csrf"):
                if request.path.startswith("/api/"):
                    return jsonify(ok=False, error="Your session expired. Please refresh the page."), 400
                abort(400)

    def own_prediction(pid):
        p = db.session.get(PredictionHistory, pid)
        if p is None:
            abort(404)
        return p

    def report_path(p):
        rep = PredictionReport.query.filter_by(prediction_id=p.id).first()
        path = Config.REPORT_DIR / (rep.report_filename if rep else f"wildfire_report_{p.id}.pdf")
        if not path.exists():
            from services.report_service import build_pdf
            build_pdf(p, path)
            if rep is None:
                db.session.add(PredictionReport(prediction_id=p.id, report_filename=path.name))
                db.session.commit()
        return path

    def read_eval(name):
        """Evaluation results written by models/train_model.py ({} when missing)."""
        try:
            return json.loads((Config.EVAL_DIR / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ---------------------------------------------------------------- public pages
    @app.route("/")
    def index():
        return render_template("index.html", metrics=read_eval("metrics.json"))

    # ---------------------------------------------------------------- prediction
    @app.route("/predict")
    def predict_page():
        return render_template("predict.html", image_ext=sorted(Config.IMAGE_EXTENSIONS),
                               video_ext=sorted(Config.VIDEO_EXTENSIONS))

    @app.route("/api/predict", methods=["POST"])
    def api_predict():
        f = request.files.get("file")
        if not f or not f.filename:
            return jsonify(ok=False, error="Please choose an image or video to analyse."), 400
        ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
        if ext in Config.IMAGE_EXTENSIONS:
            kind = "Image"
        elif ext in Config.VIDEO_EXTENSIONS:
            kind = "Video"
        else:
            return jsonify(ok=False, error="Unsupported file type. Upload an image (JPG, PNG, WEBP, BMP, TIFF...) "
                                           "or a video (MP4, AVI, MOV, MKV, WEBM...)."), 400
        tmp = Config.TEMP_DIR / f"{uuid.uuid4().hex}.{ext}"
        pred = None
        try:
            f.save(tmp)
            from services import analysis_service as A
            with app.lock:
                res = (A.analyze_image if kind == "Image" else A.analyze_video)(predictor, shap_service(), tmp)
            pred = PredictionHistory(
                user_id=app.guest_user_id, input_type=kind, filename=Path(f.filename).name[:255],
                fire_severity=res["fire"], smoke_intensity=res["smoke"], overall_risk=res["risk"],
                confidence=round(res["confidence"], 2), prediction_summary=res["summary"],
                shap_explanation=res["explanation"], frames_analyzed=res["frames"])
            db.session.add(pred); db.session.flush()
            assets = A.save_assets(pred.id, res["items"])
            pred.details_json = json.dumps({"items": assets, **res["stats"]})
            db.session.flush()
            from services.report_service import build_pdf
            name = f"wildfire_report_{pred.id}.pdf"
            build_pdf(pred, Config.REPORT_DIR / name)
            db.session.add(PredictionReport(prediction_id=pred.id, report_filename=name))
            db.session.commit()
            return jsonify(ok=True, url=url_for("details", pid=pred.id))
        except ValueError as exc:                               # unreadable / invalid input
            _discard(pred)
            return jsonify(ok=False, error=str(exc)), 400
        except Exception:
            log.exception("prediction failed")
            _discard(pred)
            return jsonify(ok=False, error="We could not analyse this file. Please try a different one."), 500
        finally:
            tmp.unlink(missing_ok=True)                         # upload is always removed

    def _discard(pred):
        db.session.rollback()
        if pred is not None and pred.id:
            from services.analysis_service import remove_assets
            remove_assets(pred.id)
            (Config.REPORT_DIR / f"wildfire_report_{pred.id}.pdf").unlink(missing_ok=True)

    @app.route("/prediction/<int:pid>")
    def details(pid):
        p = own_prediction(pid)
        return render_template("details.html", p=p, recs=RECOMMENDATIONS[RISK_LEVELS.index(p.overall_risk)],
                               d=p.details)

    @app.route("/results/<int:pid>")
    def results(pid):
        return redirect(url_for("details", pid=pid))

    @app.route("/prediction/<int:pid>/report")
    def download_report(pid):
        p = own_prediction(pid)
        return send_file(report_path(p), as_attachment=True, download_name=f"wildfire_report_{pid}.pdf",
                         mimetype="application/pdf")

    # ---------------------------------------------------------------- history
    @app.route("/history")
    def history():
        a = request.args
        q = PredictionHistory.query
        if a.get("q"):
            s = a["q"].strip().lstrip("#")
            cond = [PredictionHistory.filename.ilike(f"%{s}%")]
            if s.isdigit():
                cond.append(PredictionHistory.id == int(s))
            q = q.filter(or_(*cond))
        for key, col in (("type", "input_type"), ("fire", "fire_severity"), ("smoke", "smoke_intensity"), ("risk", "overall_risk")):
            if a.get(key):
                q = q.filter(getattr(PredictionHistory, col) == a[key])
        try:
            if a.get("from"):
                q = q.filter(PredictionHistory.created_at >= datetime.strptime(a["from"], "%Y-%m-%d"))
            if a.get("to"):
                q = q.filter(PredictionHistory.created_at < datetime.strptime(a["to"], "%Y-%m-%d") + timedelta(days=1))
        except ValueError:
            flash("Invalid date filter ignored.", "warning")
        page = q.order_by(PredictionHistory.created_at.desc()).paginate(
            page=a.get("page", 1, type=int), per_page=10, error_out=False)
        args = {k: v for k, v in a.items() if k != "page" and v}
        return render_template("history.html", page=page, args=args)

    @app.route("/history/<int:pid>/delete", methods=["POST"])
    def delete_prediction(pid):
        _delete(own_prediction(pid))
        db.session.commit()
        flash(f"Prediction #{pid} deleted.", "success")
        return redirect(request.form.get("next") or url_for("history"))

    @app.route("/history/clear", methods=["POST"])
    def clear_history():
        for p in PredictionHistory.query.all():
            _delete(p)
        db.session.commit()
        flash("Your prediction history was cleared.", "success")
        return redirect(url_for("history"))

    def _delete(p):
        from services.analysis_service import remove_assets
        for r in p.reports:
            (Config.REPORT_DIR / r.report_filename).unlink(missing_ok=True)
        remove_assets(p.id)
        db.session.delete(p)

    # ---------------------------------------------------------------- dashboard
    @app.route("/dashboard")
    def dashboard():
        recent = (PredictionHistory.query
                  .order_by(PredictionHistory.created_at.desc()).limit(6).all())
        return render_template("dashboard.html", recent=recent)

    @app.route("/api/dashboard")
    def api_dashboard():
        rows = PredictionHistory.query.all()
        none_f, none_s = FIRE_LEVELS[0], SMOKE_LEVELS[0]
        days = [(datetime.utcnow() - timedelta(days=i)).date() for i in range(29, -1, -1)]
        per_day = Counter((r.created_at.date(), r.input_type) for r in rows)
        fc, sc = Counter(r.fire_severity for r in rows), Counter(r.smoke_intensity for r in rows)
        return jsonify(
            totals={"total": len(rows), "images": sum(r.input_type == "Image" for r in rows),
                    "videos": sum(r.input_type == "Video" for r in rows),
                    "fire": sum(r.fire_severity != none_f for r in rows),
                    "smoke": sum(r.smoke_intensity != none_s for r in rows),
                    "high_risk": sum(r.overall_risk in ("High Risk", "Critical Risk") for r in rows)},
            fire={"labels": FIRE_LEVELS, "values": [fc.get(l, 0) for l in FIRE_LEVELS]},
            smoke={"labels": SMOKE_LEVELS, "values": [sc.get(l, 0) for l in SMOKE_LEVELS]},
            history={"labels": [d.strftime("%d %b") for d in days],
                     "images": [per_day.get((d, "Image"), 0) for d in days],
                     "videos": [per_day.get((d, "Video"), 0) for d in days]})

    # ---------------------------------------------------------------- model performance
    @app.route("/model-performance")
    def model_performance():
        m = read_eval("metrics.json")
        cm = m.get("confusion_matrix", [])
        wrong = sum(map(sum, cm)) - sum(row[i] for i, row in enumerate(cm))
        return render_template("performance.html", m=m, wrong=wrong, data=read_eval("dataset_summary.json"))

    @app.errorhandler(413)
    def too_large(_):
        return jsonify(ok=False, error="That file is too large (limit 500 MB)."), 413

    @app.errorhandler(404)
    def nf(_):
        return render_template("error.html", code=404, msg="We couldn't find that page."), 404

    @app.errorhandler(400)
    def bad(_):
        return render_template("error.html", code=400, msg="Your session expired. Please go back and try again."), 400

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False, threaded=True)
