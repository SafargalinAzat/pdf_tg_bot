import psycopg2
import os

class Postgres:
    def __init__(self):
        self.connection = None
        self.connect()
        self.init_db()

    def connect(self):
        try:
            self.connection = psycopg2.connect(
                host=os.getenv('POSTGRES_HOST'),
                port=os.getenv('POSTGRES_PORT'),
                database=os.getenv('POSTGRES_DB'),
                user=os.getenv('POSTGRES_USER'),
                password=os.getenv('POSTGRES_PASSWORD')
            )
        except Exception as e:
            print(f"err connection db: {e}")

    def init_db(self):
        if not self.connection:
            return
        
        try:
            with self.connection.cursor() as cursor:
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS users (
                        telegram_id bigint primary key,
                        first_name text not null,
                        last_name text null,
                        username text null,
                        language_code text null,
                        is_deleted boolean default false,
                        from_source text,
                        created_at timestamp without time zone default now()
                    )
                ''')
                
                self.connection.commit()
                
        except Exception as e:
            print(f"cannot make user deleted: ${e}")
            self.connection.rollback()

    def save_user(self, user: dict):
        if not self.connection:
            return

        try:
            with self.connection.cursor() as cursor:
                cursor.execute('''
                    INSERT INTO users (telegram_id, first_name, last_name, username, language_code, from_source)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (telegram_id) 
                    DO UPDATE SET 
                        is_deleted = false
                ''', (
                    user.get('telegram_id'),
                    user.get('first_name'),
                    user.get('last_name'),
                    user.get('username'),
                    user.get('language_code'),
                    user.get('from_source'),
                ))
                self.connection.commit()
                
        except Exception as e:
            print(f"cannot save user: ${e}")
            self.connection.rollback()

    def mark_user_deleted(self, telegram_id: int):
        if not self.connection:
            return
        
        try:
            with self.connection.cursor() as cursor:
                cursor.execute('''
                    UPDATE users 
                    SET is_deleted = true 
                    WHERE telegram_id = %s
                ''', (telegram_id,))
                self.connection.commit()
                return cursor.rowcount > 0
                
        except Exception as e:
            self.connection.rollback()

    def get_all_users(self):
        if not self.connection:
            return []
        
        try:
            with self.connection.cursor() as cursor:
                cursor.execute('''
                    SELECT telegram_id
                    FROM users
                    WHERE is_deleted = false
                ''')
                users_tuples = cursor.fetchall()
                users = [user[0] for user in users_tuples]
                return users
        except Exception as e:
            return []


                