To run your Flask app using Docker, you'll need to create a Dockerfile and then use Docker to build and run your application. Here's a step-by-step guide:
1. Prerequisites:
* Docker installed on your system.


2. Project Setup:
* Create a directory for your Flask project.
* Place your Flask application file (e.g., `app.py`) in this directory.
* If you have any dependencies, create a `requirements.txt` file:

* ```bash
    uv pip freeze > requirements.txt
    ```

* Create a `Dockerfile` in the same directory.


3. Dockerfile:
* The `Dockerfile` contains instructions for building a Docker image for your Flask application. Here's a common example:

    ```dockerfile
    # Use a Python base image (you can choose a specific version)
    FROM python:3.11-slim

    # Set the working directory inside the container
    WORKDIR /app

    # Copy the requirements file into the container
    COPY requirements.txt /app

    # Install the Python dependencies using pip or uv
    RUN pip install --no-cache-dir -r /app/requirements.txt
    #Or if you want to use uv
    #RUN pip install uv && uv pip install --no-cache-dir -r /app/requirements.txt

    # Copy the application code into the container
    COPY . /app

    # Ensure instance directory exists for persistent SQLite database storage
    RUN mkdir -p /app/instance

    # Volume for SQLite database persistence
    VOLUME ["/app/instance"]

    # Expose the port that your Flask app will run on (default is 5001)
    EXPOSE 5001

    # Command to run the Flask application.  Use gunicorn for production.
    CMD ["gunicorn", "--bind", "0.0.0.0:5001", "main:app"]
    # If your Flask app is in a file named "app.py" and the Flask
    # application instance is named "app".  Adjust as needed.
    ```


4. Build the Docker Image:
* Open a terminal or command prompt.
* Navigate to the directory containing your `Dockerfile`.
* Build the Docker image:

    ```bash
    docker build -t my-flask-app .
    ```

    * `docker build`:  The command to build a Docker image.
    * `-t my-flask-app`:  Tags the image with the name "my-flask-app".  Choose a meaningful name.
    * `.`:  Specifies the current directory as the build context (where the Dockerfile and application code are located).


5. Run the Docker Container:
* Run the Docker container based on the image you just built with volume persistence and automatic restart:

    ```bash
    docker run -d -p 5001:5001 -v "$(pwd)/instance":/app/instance --restart unless-stopped my-flask-app
    ```

    * `docker run`:  The command to run a container.
    * `-d`:  Runs the container in detached mode (in the background).
    * `-p 5001:5001`:  Maps port 5001 on your host machine to port 5001 inside the container.  This allows you to access the Flask app from your browser.
    * `-v "$(pwd)/instance":/app/instance`:  Mounts the local instance directory to persist the SQLite database to disk.
    * `--restart unless-stopped`:  Ensures the container automatically restarts if it stops unexpectedly.
    * `my-flask-app`:  The name of the image to run.


6. Access the Application:
* Open your web browser and go to `http://localhost:5001/`.  You should see your Flask application running.


Explanation:
Dockerfile: A blueprint for creating a Docker image. It specifies the base image, dependencies, application code, and the command to run.
Image: A lightweight, standalone, executable package that includes everything needed to run an application (code, runtime, system tools, system libraries, settings).
Container: A running instance of a Docker image.
Using Docker Compose (Optional, for more complex apps):
If your application has multiple services (e.g., a database), you can use Docker Compose to define and manage them.
Create a docker-compose.yml file:
```yaml
version: '3.8'
services:
  timetracker:
    build:
      context: .
      dockerfile: Dockerfile
    ports:
      - "5001:5001"
    volumes:
      - ./instance:/app/instance  # Maps the local SQLite database directory to persist data to disk
    restart: unless-stopped
    environment:
      - FLASK_APP=main.py
      - FLASK_ENV=production
```

To run the application using the helper script:
```bash
bash docker.sh
```

Run the application with Docker Compose:
```bash
docker-compose up -d  # -d runs in detached mode (in the background)
```

The docker-compose.yml and Docker configuration ensure that the SQLite database directory (`/app/instance`) is persisted to disk on the host machine (`./instance`). This ensures that your database data persists across container restarts, stops, and rebuilds.

When the container restarts (either manually or due to the "restart: unless-stopped" policy if it crashes or stops unexpectedly), it will automatically reconnect to the same SQLite database on disk. This happens because:
1. Docker volumes/bind mounts persist data independently of container lifecycles
2. When a container starts, Docker automatically mounts the configured instance directory
3. The Flask application is configured to look for the database in the instance folder
4. SQLAlchemy's "pool_pre_ping" option helps ensure database connections are reestablished after interruptions

To stop the application:
```bash
docker-compose down  # This stops the containers while preserving database data on disk
```
