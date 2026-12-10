# Models

Phase 6: the VehiDE damage model for real photos.

- `vehide_train.ipynb`: Kaggle notebook (GPU T4, about 2 h 15 min). It converts VehiDE to the YOLO
  format, trains YOLOv8n-seg with a hard time box, and measures it on the official VehiDE validation
  split, which training never sees. It writes `best.pt`, `best.onnx`, `metrics.json`, plots and
  sample predictions. `metrics.json` is committed as `results/vehide/metrics.json`.
- `vehide-yolov8n-seg.pt`: the trained weights (`best.pt`), read by `vericlaim/agents/photo_model.py`
  when `ultralytics` is installed. Other weight files (`*.pt`) are gitignored.
