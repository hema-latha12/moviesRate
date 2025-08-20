

from flask import Flask, render_template, request, redirect, url_for, session, flash
import sqlite3
import os
import hashlib
from functools import wraps
import requests
import uuid

# Flask app setup
app = Flask(__name__)
app.secret_key = 'your_secret_key_here'  # Change this to a secure random value
DATABASE = 'movies.db'

def get_db_connection():
    conn = sqlite3.connect(DATABASE, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this page.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function




# Home page: show movies and votes, with OMDb search
OMDB_API_KEY = '4a919f80'


# Home page: Top 5 most wanted dubs
@app.route('/')
def index():
    conn = get_db_connection()
    leaderboard = conn.execute('''
        SELECT m.title, v.language, COUNT(*) as votes
        FROM votes v
        JOIN movies m ON v.movie_id = m.id
        GROUP BY v.movie_id, v.language
        ORDER BY votes DESC
        LIMIT 5
    ''').fetchall()
    conn.close()
    return render_template('index.html', leaderboard=leaderboard)

# Voting/search page
@app.route('/vote', methods=['GET', 'POST'])
def vote_page():
    q = request.args.get('q', '').strip()
    omdb_movie = None
    omdb_error = None
    conn = get_db_connection()
    if q:
        movies = conn.execute('SELECT * FROM movies WHERE title LIKE ?', (f'%{q}%',)).fetchall()
        if not movies:
            r = requests.get(f'http://www.omdbapi.com/?apikey={OMDB_API_KEY}&t={q}')
            if r.status_code == 200:
                data = r.json()
                if data.get('Response') == 'True':
                    omdb_movie = {
                        'title': data.get('Title'),
                        'image_url': data.get('Poster') if data.get('Poster') != 'N/A' else '',
                        'description': data.get('Plot'),
                        'year': data.get('Year'),
                        'imdb_id': data.get('imdbID')
                    }
                else:
                    omdb_error = data.get('Error', 'Movie not found.')
            else:
                omdb_error = 'Error contacting OMDb API.'
    else:
        movies = conn.execute('SELECT * FROM movies').fetchall()
    vote_counts = conn.execute('SELECT movie_id, language, COUNT(*) as count FROM votes GROUP BY movie_id, language').fetchall()
    vote_dict = {}
    for v in vote_counts:
        vote_dict.setdefault(v['movie_id'], {})[v['language']] = v['count']
    conn.close()
    return render_template('vote.html', movies=movies, vote_dict=vote_dict, omdb_movie=omdb_movie, omdb_error=omdb_error, q=q)

# Add OMDb movie to local DB

@app.route('/add_omdb', methods=['POST'])
@login_required
def add_omdb():
    title = request.form['title']
    image_url = request.form['image_url']
    description = request.form['description']
    language = request.form['language']
    user_id = session['user_id']
    conn = get_db_connection()
    # Avoid duplicates
    exists = conn.execute('SELECT * FROM movies WHERE title=?', (title,)).fetchone()
    if not exists:
        conn.execute('INSERT INTO movies (title, image_url, description) VALUES (?, ?, ?)', (title, image_url, description))
        movie_id = conn.execute('SELECT id FROM movies WHERE title=?', (title,)).fetchone()['id']
        # Cast initial vote for selected language
        conn.execute('INSERT INTO votes (movie_id, language, user_id) VALUES (?, ?, ?)', (movie_id, language, user_id))
        conn.commit()
        flash('Movie added and your vote submitted!', 'success')
    else:
        movie_id = exists['id']
        # Only vote if not already voted for this language
        already_voted = conn.execute('SELECT * FROM votes WHERE movie_id=? AND language=? AND user_id=?', (movie_id, language, user_id)).fetchone()
        if not already_voted:
            conn.execute('INSERT INTO votes (movie_id, language, user_id) VALUES (?, ?, ?)', (movie_id, language, user_id))
            conn.commit()
            flash('Your vote has been submitted for this movie!', 'success')
        else:
            flash('You have already voted for this movie in this language.', 'info')
    conn.close()
    return redirect(url_for('index', q=title))

# Movie detail page
@app.route('/movie/<int:movie_id>', methods=['GET', 'POST'])
@login_required
def movie_detail(movie_id):
    conn = get_db_connection()
    movie = conn.execute('SELECT * FROM movies WHERE id=?', (movie_id,)).fetchone()
    vote_counts = conn.execute('SELECT language, COUNT(*) as count FROM votes WHERE movie_id=? GROUP BY language', (movie_id,)).fetchall()
    user_id = session['user_id']
    user_votes = conn.execute('SELECT language FROM votes WHERE movie_id=? AND user_id=?', (movie_id, user_id)).fetchall()
    user_voted_langs = [v['language'] for v in user_votes]
    conn.close()
    if request.method == 'POST':
        language = request.form['language']
        if language in user_voted_langs:
            flash('You have already voted for this language.', 'info')
        else:
            conn = get_db_connection()
            conn.execute('INSERT INTO votes (movie_id, language, user_id) VALUES (?, ?, ?)', (movie_id, language, user_id))
            conn.commit()
            conn.close()
            flash('Vote submitted!', 'success')
        return redirect(url_for('movie_detail', movie_id=movie_id))
    return render_template('movie_detail.html', movie=movie, vote_counts=vote_counts, user_voted_langs=user_voted_langs)


# Voting route (only one vote per user per movie-language)
@app.route('/vote', methods=['POST'])
@login_required
def vote():
    movie_id = request.form['movie_id']
    language = request.form['language']
    user_id = session['user_id']
    conn = get_db_connection()
    # Check if user already voted for this movie-language
    existing = conn.execute('SELECT * FROM votes WHERE movie_id=? AND language=? AND user_id=?', (movie_id, language, user_id)).fetchone()
    if existing:
        flash('You have already voted for this movie in this language.', 'info')
    else:
        conn.execute('INSERT INTO votes (movie_id, language, user_id) VALUES (?, ?, ?)', (movie_id, language, user_id))
        conn.commit()
        flash('Vote submitted!', 'success')
    conn.close()
    return redirect(url_for('index'))


# Add movie form and logic
@app.route('/add', methods=['GET', 'POST'])
@login_required
def add_movie():
    if request.method == 'POST':
        title = request.form['title']
        image_url = request.form['image_url']
        description = request.form['description']
        conn = get_db_connection()
        conn.execute('INSERT INTO movies (title, image_url, description) VALUES (?, ?, ?)', (title, image_url, description))
        conn.commit()
        conn.close()
        return redirect(url_for('index'))
    return render_template('add_movie.html')


# User registration

@app.route('/register', methods=['GET', 'POST'])
def register():
    token = None
    email = None
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        password_hash = hash_password(password)
        token = str(uuid.uuid4())
        try:
            conn = get_db_connection()
            conn.execute('INSERT INTO users (email, password_hash, verification_token) VALUES (?, ?, ?)', (email, password_hash, token))
            conn.commit()
            conn.close()
            # Instead of redirect, show token on registration page
            return render_template('register.html', token=token, email=email)
        except sqlite3.IntegrityError:
            flash('Email already registered.', 'danger')
    return render_template('register.html', token=token, email=email)


# Email verification (manual entry)
@app.route('/verify', methods=['GET', 'POST'])
def verify():
    if request.method == 'POST':
        email = request.form['email']
        token = request.form['token']
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        if user and user['verification_token'] == token:
            conn.execute('UPDATE users SET is_verified = 1 WHERE email = ?', (email,))
            conn.commit()
            flash('Email verified! You can now log in.', 'success')
        else:
            flash('Invalid token or email.', 'danger')
        conn.close()
    return render_template('verify.html')

# Login
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        password_hash = hash_password(password)
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        conn.close()
        if user and user['password_hash'] == password_hash:
            session['user_id'] = user['id']
            session['email'] = user['email']
            session['is_verified'] = user['is_verified']
            if user['is_verified']:
                flash('Logged in successfully!', 'success')
                return redirect(url_for('index'))
            else:
                flash('Please verify your email before logging in.', 'warning')
        else:
            flash('Invalid credentials.', 'danger')
    return render_template('login.html')

# Logout
@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out.', 'info')
    return redirect(url_for('login'))


def create_tables():
    conn = sqlite3.connect(DATABASE)
    conn.execute('''CREATE TABLE IF NOT EXISTS movies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        image_url TEXT,
        description TEXT
    )''')
    # Add columns if upgrading from old version
    try:
        conn.execute('ALTER TABLE movies ADD COLUMN image_url TEXT')
    except sqlite3.OperationalError:
        pass
    try:
        conn.execute('ALTER TABLE movies ADD COLUMN description TEXT')
    except sqlite3.OperationalError:
        pass
    conn.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        is_verified INTEGER DEFAULT 0,
        verification_token TEXT
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS votes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        movie_id INTEGER,
        language TEXT,
        user_id INTEGER,
        FOREIGN KEY(movie_id) REFERENCES movies(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )''')
    conn.commit()
    conn.close()

if __name__ == '__main__':
    create_tables()
    app.run(debug=True)
