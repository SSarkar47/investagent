import os

def supabase_client():
    from supabase import create_client
    return create_client(
        os.environ["SUPABASE_URL"],
        os.environ["SUPABASE_WRITER_KEY"],  # scoped writer role only - NOT the service key
    )
