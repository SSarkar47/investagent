"""
Run this file to register and start serving both pipeline schedules.

    python pipeline/deploy.py

Requires PREFECT_API_URL to be set if using a hosted Prefect server.
"""
from pipeline.flows import scraping_pipeline, retry_errors

if __name__ == "__main__":
    import threading

    def serve_scraping():
        scraping_pipeline.serve(
            name="scraping-pipeline-6h",
            cron="0 */6 * * *",  # every 6 hours
        )

    def serve_retry():
        retry_errors.serve(
            name="retry-errors-daily",
            cron="0 2 * * *",    # daily at 02:00 UTC
        )

    t1 = threading.Thread(target=serve_scraping, daemon=True)
    t2 = threading.Thread(target=serve_retry, daemon=True)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
