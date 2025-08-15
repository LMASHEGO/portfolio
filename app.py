from flask import Flask, render_template, request, redirect, url_for, flash
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
import psycopg2
from psycopg2 import pool
from dotenv import load_dotenv
import os
import bcrypt

load_dotenv()

app = Flask(__name__, static_folder='static')
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY')

# PostgreSQL connection pool
try:
    database_url = os.getenv('DATABASE_URL')
    print(f"Attempting to connect with DATABASE_URL: {database_url}")
    if database_url.startswith('postgresql://'):
        # Handle URL format
        db_pool = psycopg2.pool.SimpleConnectionPool(minconn=1, maxconn=20, dsn=database_url)
    else:
        # Handle key-value format
        params = dict(pair.split('=') for pair in database_url.split(' '))
        db_pool = psycopg2.pool.SimpleConnectionPool(
            minconn=1,
            maxconn=20,
            host=params['host'],
            port=params['port'],
            dbname=params['dbname'],
            user=params['user'],
            password=params['password']
        )
    if db_pool:
        print("Connection pool created successfully")
except (psycopg2.OperationalError, KeyError, ValueError) as e:
    print(f"Failed to create connection pool: {e}")
    exit(1)

# Create tables
try:
    conn = db_pool.getconn()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            username VARCHAR(50) UNIQUE NOT NULL,
            password VARCHAR(255) NOT NULL,
            email VARCHAR(100) UNIQUE NOT NULL,
            first_name VARCHAR(50),
            last_name VARCHAR(50)
        );
        CREATE TABLE IF NOT EXISTS projects (
            id SERIAL PRIMARY KEY,
            title VARCHAR(100) NOT NULL,
            description TEXT NOT NULL,
            link VARCHAR(255)
        )
    """)
    conn.commit()
    cursor.close()
    db_pool.putconn(conn)
    print('Connected to PostgreSQL and tables created')
except psycopg2.Error as e:
    print(f"Database error during table creation: {e}")
    exit(1)

# Flask-Login setup
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

class User(UserMixin):
    def __init__(self, id, username):
        self.id = id
        self.username = username

@login_manager.user_loader
def load_user(user_id):
    conn = db_pool.getconn()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username FROM users WHERE id = %s", (user_id,))
    user = cursor.fetchone()
    cursor.close()
    db_pool.putconn(conn)
    if user:
        return User(user[0], user[1])
    return None

@app.route('/')
def home():
    return render_template('home.html')

@app.route('/projects')
def projects():
    query = request.args.get('query', '')
    conn = db_pool.getconn()
    cursor = conn.cursor()
    if query:
        cursor.execute("SELECT * FROM projects WHERE title ILIKE %s OR description ILIKE %s",
                       (f'%{query}%', f'%{query}%'))
    else:
        cursor.execute("SELECT * FROM projects")
    projects = cursor.fetchall()
    cursor.close()
    db_pool.putconn(conn)
    return render_template('projects.html', projects=projects, query=query)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('home'))
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = db_pool.getconn()
        cursor = conn.cursor()
        cursor.execute("SELECT id, username, password FROM users WHERE username = %s", (username,))
        user = cursor.fetchone()
        cursor.close()
        db_pool.putconn(conn)
        if user and bcrypt.checkpw(password.encode('utf-8'), user[2].encode('utf-8')):
            user_obj = User(user[0], user[1])
            login_user(user_obj)
            flash('Logged in successfully!', 'success')
            return redirect(url_for('home'))
        flash('Invalid username or password', 'error')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('home'))
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        email = request.form['email']
        first_name = request.form['first_name']
        last_name = request.form['last_name']
        hashed_password = bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt())
        conn = db_pool.getconn()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO users (username, password, email, first_name, last_name) VALUES (%s, %s, %s, %s, %s)",
                (username, hashed_password.decode('utf-8'), email, first_name, last_name)
            )
            conn.commit()
            flash('Registration successful! Please log in.', 'success')
            return redirect(url_for('login'))
        except psycopg2.IntegrityError as e:
            conn.rollback()
            flash('Username or email already exists', 'error')
        finally:
            cursor.close()
            db_pool.putconn(conn)
    return render_template('register.html')

@app.route('/admin', methods=['GET', 'POST'])
@login_required
def admin():
    editing_project = None
    if request.method == 'POST':
        action = request.form.get('action')
        conn = db_pool.getconn()
        cursor = conn.cursor()
        if action == 'add':
            title = request.form['title']
            description = request.form['description']
            link = request.form.get('link', '')
            cursor.execute(
                "INSERT INTO projects (title, description, link) VALUES (%s, %s, %s)",
                (title, description, link)
            )
            conn.commit()
            flash('Project added successfully!', 'success')
        elif action == 'edit':
            project_id = request.form['id']
            title = request.form['title']
            description = request.form['description']
            link = request.form.get('link', '')
            cursor.execute(
                "UPDATE projects SET title = %s, description = %s, link = %s WHERE id = %s",
                (title, description, link, project_id)
            )
            conn.commit()
            flash('Project updated successfully!', 'success')
        elif action == 'delete':
            project_id = request.form['id']
            cursor.execute("DELETE FROM projects WHERE id = %s", (project_id,))
            conn.commit()
            flash('Project deleted successfully!', 'success')
        cursor.close()
        db_pool.putconn(conn)
        return redirect(url_for('admin'))

    conn = db_pool.getconn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM projects")
    projects = cursor.fetchall()
    cursor.close()
    db_pool.putconn(conn)
    return render_template('admin.html', projects=projects, editing_project=editing_project)

@app.route('/edit/<int:project_id>')
@login_required
def edit(project_id):
    conn = db_pool.getconn()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM projects WHERE id = %s", (project_id,))
    project = cursor.fetchone()
    cursor.close()
    db_pool.putconn(conn)
    if project:
        return render_template('admin.html', projects=[], editing_project=project)
    flash('Project not found', 'error')
    return redirect(url_for('admin'))

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Logged out successfully!', 'success')
    return redirect(url_for('home'))

if __name__ == '__main__':
    app.run(debug=True)