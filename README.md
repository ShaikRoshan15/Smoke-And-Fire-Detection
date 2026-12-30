# Wildfire and Smoke Detection System

An AI-powered Flask web application that analyses images and videos for:

- Fire
- Smoke
- Fire and smoke severity
- Overall wildfire risk
- SHAP explanation heatmaps
- Prediction history and PDF reports

The application uses PyTorch, OpenCV, SHAP, Flask, SQLAlchemy and SQLite.

---

## Download and Run on Windows

### 1. Requirements

Install **Python 3.12** with the **Add Python to PATH** option enabled.

Install the **Microsoft Visual C++ 2015-2022 Redistributable (x64)** once. This Windows runtime is required by PyTorch.

If `winget` is available, open PowerShell and run:

```powershell
winget install --exact --id Microsoft.VCRedist.2015+.x64
```

This package is ready to run. It already includes:

- `models/trained_model.pth`
- `models/class_mapping.json`
- `models/preprocessing_config.json`
- `models/shap_background.npy`

You do **not** need to create a virtual environment or train the model again.

### 2. Extract the ZIP

Download the ZIP file and extract it. Open the extracted folder so that you can see:

```text
app.py
requirements.txt
models/
templates/
static/
```

Open **Command Prompt** or **PowerShell** inside this folder:

- Right-click inside the folder.
- Select **Open in Terminal** or **Open in Command Prompt**.

### 3. Run with two commands

```powershell
py -3.12 -m pip install --user -r requirements.txt
py -3.12 app.py
```

If `py` is not available on your computer, replace `py` with `python`:

```powershell
python -m pip install --user -r requirements.txt
python app.py
```

After the second command starts successfully, open:

**http://127.0.0.1:5000**

Keep the Command Prompt or PowerShell window open while using the application.

To stop the application, press `Ctrl+C` in that window.

---

## Using the Application

1. Open **http://127.0.0.1:5000**.
2. Open the **Analyze** page.
3. Upload an image or video.
4. View the detected fire or smoke level, risk level, explanation and SHAP visualisation.
5. Download the generated PDF report.
6. Open **History** to view or delete previous predictions.
7. Open **Dashboard** for a summary of your analyses.
8. Open **Model Performance** for the model's test accuracy, confusion matrix and training curves.

Supported image formats include JPG, JPEG, PNG, WEBP, BMP and TIFF.

Supported video formats include MP4, AVI, MOV, MKV, WMV, M4V and WEBM.

The ZIP also contains a `Sample` folder with example fire, smoke and non-fire images.

---

## Project Structure

```text
app.py                  Flask application and routes
config.py               Application and model configuration
requirements.txt        Python package requirements

database/               SQLite database setup and models
models/                 Trained model and model configuration
services/               Prediction, SHAP, video and report services
templates/              HTML pages
static/                 CSS, JavaScript and generated result images
instance/               SQLite database
reports/                Generated PDF reports
uploads/temporary/      Temporary uploads removed after analysis
Sample/                 Example images for testing
tests/                  Automated tests
```

---

## 3D Interface

The forest behind every page is drawn live in the browser with WebGL. No images or models are downloaded for it.

- `static/js/scene.js`: the forest, fire, smoke, sky and camera. On a result page, the fire and smoke match the detected levels.
- `static/js/relief.js`: the rotatable 3D evidence view on result pages.
- `static/vendor/three.module.min.js`: Three.js r160, stored locally.

The animation stops when the system is set to reduce motion. Browsers without WebGL 2 show a plain sky instead.

---

## Database and Generated Files

The SQLite database is created automatically at:

```text
instance/wildfire.db
```

Generated prediction images and PDFs are stored in:

```text
static/results/
reports/
```

Uploaded files are copied only to the temporary uploads folder during analysis and are removed afterward.

Deleting a prediction from History removes its database record, result images and PDF report.

---

## Troubleshooting

### `py` is not recognized

Use `python` instead:

```powershell
python -m pip install --user -r requirements.txt
python app.py
```

### `python` is not recognized

Reinstall Python and enable **Add Python to PATH**, or use the Python installer launcher command `py`.

### The page does not open

Wait until the terminal shows that the Flask server is running, then open:

**http://127.0.0.1:5000**

### The model or SHAP file is missing

Do not move or delete files from the `models` folder. Redownload and extract the complete ZIP if any of these files are missing:

```text
models/trained_model.pth
models/class_mapping.json
models/preprocessing_config.json
models/shap_background.npy
```

### Package installation fails

Try:

```powershell
py -m pip install --upgrade pip
py -m pip install --user -r requirements.txt
```
