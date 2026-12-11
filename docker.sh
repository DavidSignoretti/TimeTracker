# Ensure local instance directory exists for database persistence
mkdir -p instance/prod
mkdir -p instance/dev

# Build the image
docker build -t xstrat-pd-tracker .

# Stop and remove existing container if it exists
docker stop xstrat-pd-tracker 2>/dev/null || true
docker rm xstrat-pd-tracker 2>/dev/null || true

# Run the container
docker run -d --name xstrat-pd-tracker \
  -p 5001:5001 \
  -v "$(pwd)/instance/prod":/app/instance/prod \
  -e FLASK_APP=main.py \
  -e FLASK_ENV=production \
  --restart unless-stopped \
  xstrat-pd-tracker
