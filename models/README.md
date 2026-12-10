# Models

Phase 6: VehiDE image model.

- `vehide_train.ipynb`: Kaggle notebook (GPU T4, about 1 h 45 min). It converts VehiDE to the YOLO format,
  trains YOLOv8n-seg with a hard time box, and measures it on the official VehiDE validation split,
  which training never sees. It writes `best.pt`, `best.onnx`, `metrics.json`, plots and sample predictions.
- Weight files (`*.pt`) are gitignored.
