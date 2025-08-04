import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import WebDriverException, TimeoutException
from urllib.parse import urlparse
import time
import threading
import queue # For thread-safe queue

class URLResolver:
    """
    Resolves URLs, handling redirects using requests and optionally Selenium
    with a managed pool of WebDriver instances for efficiency in threaded environments.
    """
    def __init__(self, use_cache=True, max_retries=2, timeout=8, selenium_pool_size=3):
        """
        Initializes the resolver.

        Args:
            use_cache (bool): Whether to cache resolved URLs.
            max_retries (int): Max retries for requests.
            timeout (int): Timeout in seconds for requests and Selenium page load.
            selenium_pool_size (int): Number of Selenium WebDriver instances to keep in the pool.
                                      Should ideally match or be slightly less than the number
                                      of worker threads calling resolve().
        """
        self.use_cache = use_cache
        self.max_retries = max_retries
        self.timeout = timeout
        self.cache = {}
        self.cache_lock = threading.Lock() # Lock for thread-safe cache access

        self.selenium_pool_size = selenium_pool_size
        # Using a queue for the driver pool makes get() and put() thread-safe
        self.driver_pool = queue.Queue(maxsize=selenium_pool_size)
        # _active_drivers helps in targeted cleanup during shutdown, especially if pool init is partial
        self._active_drivers = [] 
        self._active_drivers_lock = threading.Lock() # Lock for managing _active_drivers list

        self._pool_init_lock = threading.Lock() # Protect pool initialization
        
        # Flag to signal shutdown
        self._shutting_down = False
        
        self._initialize_driver_pool()

    def _create_driver(self):
        """Creates and returns a new Selenium WebDriver instance."""
        try:
            options = Options()
            options.add_argument("--headless")
            options.add_argument("--disable-gpu")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage") # Often needed in containerized/CI environments
            options.add_argument("--log-level=3") # Reduce console noise
            options.add_experimental_option('excludeSwitches', ['enable-logging']) # Reduce console noise

            # Ensure chromedriver is in PATH or specify path via Service object
            # from selenium.webdriver.chrome.service import Service as ChromeService
            # service = ChromeService(executable_path='/path/to/your/chromedriver')
            # driver = webdriver.Chrome(service=service, options=options)
            driver = webdriver.Chrome(options=options)
            driver.set_page_load_timeout(self.timeout)
            print(f"[Thread-{threading.get_ident()}] Created new WebDriver instance.")
            return driver
        except WebDriverException as e:
            print(f"[ERROR][Thread-{threading.get_ident()}] Failed to create WebDriver instance: {e}")
            return None
        except Exception as e:
            print(f"[ERROR][Thread-{threading.get_ident()}] Unexpected error creating WebDriver: {e}")
            return None

    def _initialize_driver_pool(self):
        """Initializes and populates the WebDriver pool."""
        with self._pool_init_lock: # Ensure only one thread initializes the pool
            # Check if already initialized or partially initialized up to the desired size
            if self.driver_pool.qsize() >= self.selenium_pool_size:
                return

            needed_drivers = self.selenium_pool_size - self.driver_pool.qsize()
            if needed_drivers <= 0:
                return

            print(f"Initializing WebDriver pool. Need to create {needed_drivers} instance(s)...")
            created_count = 0
            for _ in range(needed_drivers):
                if self._shutting_down: # Check if shutdown was initiated during init
                    break
                driver = self._create_driver()
                if driver:
                    self.driver_pool.put(driver)
                    with self._active_drivers_lock: # Protect access to _active_drivers
                        self._active_drivers.append(driver)
                    created_count += 1
                else:
                    print(f"[WARN] Could not create a driver during pool initialization. Pool might be smaller than desired.")
            
            print(f"WebDriver pool initialization attempt complete. Pool size: {self.driver_pool.qsize()}/{self.selenium_pool_size} instances. Created {created_count} new drivers.")


    def resolve(self, url: str) -> str:
        """
        Resolves the given URL, using cache, requests, and Selenium pool if necessary.

        Args:
            url (str): The URL to resolve.

        Returns:
            str: The final resolved URL, or the original URL if resolution fails.
        """
        if not url or not isinstance(url, str):
            return "" 

        original_url = url.strip()
        if not original_url:
            return ""

        # 1. Check Cache (Thread-Safe)
        with self.cache_lock:
            if self.use_cache and original_url in self.cache:
                # print(f"[Cache][Thread-{threading.get_ident()}] Cache hit for: {original_url}")
                return self.cache[original_url]

        # 2. Try with Requests
        final_url = self._resolve_with_requests(original_url)

        # 3. Try with Selenium if requests failed or didn't redirect significantly
        # Only use Selenium if the URL didn't change *and* it looks like a potentially resolvable HTTP/HTTPS URL
        if (final_url == original_url or not final_url) and urlparse(original_url).scheme in ('http', 'https'):
            # print(f"[Resolver][Thread-{threading.get_ident()}] Falling back to Selenium for: {original_url}")
            final_url = self._resolve_with_selenium_pooled(original_url)

        # Ensure we return *something*, default to original if all else fails
        result_url = final_url if (final_url and final_url.strip()) else original_url

        # 4. Update Cache (Thread-Safe)
        if self.use_cache:
            with self.cache_lock:
                self.cache[original_url] = result_url
        
        # print(f"[Resolver][Thread-{threading.get_ident()}] Resolved {original_url} to {result_url}")
        return result_url

    def _resolve_with_requests(self, url: str) -> str:
        """Resolves URL using the requests library."""
        current_url = url
        session = requests.Session() 
        session.max_redirects = 10 
        headers = { 
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,image/apng,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Connection': 'keep-alive'
        }
        session.headers.update(headers)

        for attempt in range(self.max_retries):
            try:
                response = session.get(current_url, allow_redirects=True, timeout=self.timeout)
                response.raise_for_status() 

                if response.url:
                    # print(f"[Requests][Thread-{threading.get_ident()}] Resolved {url} -> {response.url}")
                    return response.url
                break 
            except requests.exceptions.Timeout:
                # print(f"[Requests][Thread-{threading.get_ident()}] Timeout resolving {current_url} (Attempt {attempt + 1})")
                time.sleep(0.3 * (attempt + 1)) 
            except requests.exceptions.TooManyRedirects:
                print(f"[Requests][Thread-{threading.get_ident()}] Too many redirects for {url}. Returning last known URL: {current_url}")
                return current_url 
            except requests.exceptions.RequestException as e:
                # print(f"[Requests][Thread-{threading.get_ident()}] RequestException for {current_url} (Attempt {attempt + 1}): {e}")
                time.sleep(0.3 * (attempt + 1))
            except Exception as e: 
                print(f"[Requests][Thread-{threading.get_ident()}] Unexpected error for {current_url}: {e}")
                break 
        
        # print(f"[Requests][Thread-{threading.get_ident()}] Failed to resolve {url} differently via requests. Returning original.")
        return url 

    def _resolve_with_selenium_pooled(self, url: str) -> str:
        """Gets a driver from the pool, resolves URL using Selenium, and returns the driver."""
        if self._shutting_down:
            print(f"[WARN][Thread-{threading.get_ident()}] Shutdown in progress, skipping Selenium resolution for {url}")
            return url

        driver = None
        final_url = url 

        try:
            # print(f"[SeleniumPool][Thread-{threading.get_ident()}] Attempting to get driver for {url}. Pool size: {self.driver_pool.qsize()}")
            driver = self.driver_pool.get(timeout=self.timeout + 2) # Wait a bit longer than page timeout
            # print(f"[SeleniumPool][Thread-{threading.get_ident()}] Got driver for {url}")
            
            driver.get(url)
            # A small delay might be beneficial for JS-based redirects, but use WebDriverWait for reliability if needed.
            # time.sleep(0.5) 
            current_selenium_url = driver.current_url
            if current_selenium_url and current_selenium_url.strip(): # Ensure it's not empty
                 final_url = current_selenium_url
            # print(f"[Selenium][Thread-{threading.get_ident()}] Resolved {url} -> {final_url}")

            # Navigate to about:blank to free up resources from the previous page
            try:
                driver.get('about:blank')
            except Exception as e_blank:
                print(f"[Selenium][Thread-{threading.get_ident()}] Minor error navigating to about:blank for {url}: {e_blank}")
                pass

        except queue.Empty:
            print(f"[WARN][Thread-{threading.get_ident()}] Selenium driver pool timeout/empty for {url}. Resolution skipped.")
            # This means no driver was available. Original URL will be returned.
        except TimeoutException:
            print(f"[Selenium][Thread-{threading.get_ident()}] Page load timeout for {url}")
            try: 
                if driver: final_url = driver.current_url # Try to get URL even on timeout
            except Exception: pass
        except WebDriverException as e:
            print(f"[Selenium][Thread-{threading.get_ident()}] WebDriverException for {url}: {e}")
            # This driver might be broken. For simplicity, we return it to the pool.
            # A more robust system might try to quit and replace it.
        except Exception as e:
            print(f"[Selenium][Thread-{threading.get_ident()}] Unexpected error during Selenium resolution for {url}: {e}")
        finally:
            if driver:
                # print(f"[SeleniumPool][Thread-{threading.get_ident()}] Returning driver to pool for {url}. Pool size before: {self.driver_pool.qsize()}")
                self.driver_pool.put(driver) # Always return the driver
                # print(f"[SeleniumPool][Thread-{threading.get_ident()}] Driver returned. Pool size after: {self.driver_pool.qsize()}")
        
        return final_url if (final_url and final_url.strip()) else url

    def close(self):
        """Quits all WebDriver instances in the pool and tracked."""
        print(f"Shutting down URLResolver. Draining pool ({self.driver_pool.qsize()} items) and closing active drivers ({len(self._active_drivers)})...")
        self._shutting_down = True 

        # Empty the queue and quit those drivers
        while not self.driver_pool.empty():
            try:
                driver = self.driver_pool.get_nowait()
                try:
                    driver.quit()
                    print(f"[Shutdown][Thread-{threading.get_ident()}] Quit driver from queue.")
                except Exception as e_quit:
                    print(f"[Shutdown][Thread-{threading.get_ident()}] Error quitting driver from queue: {e_quit}")
                
                # Also remove from _active_drivers if it was there
                with self._active_drivers_lock:
                    if driver in self._active_drivers:
                        self._active_drivers.remove(driver)
            except queue.Empty:
                break 
            except Exception as e_get:
                 print(f"[Shutdown][Thread-{threading.get_ident()}] Error getting driver from queue during shutdown: {e_get}")


        # Quit any remaining drivers in _active_drivers (might be some that were never put back or created outside pool logic if buggy)
        with self._active_drivers_lock:
            active_drivers_copy = list(self._active_drivers) # Iterate over a copy
            for driver in active_drivers_copy:
                try:
                    driver.quit()
                    print(f"[Shutdown][Thread-{threading.get_ident()}] Quit tracked active driver.")
                    if driver in self._active_drivers: # Check again due to concurrency
                        self._active_drivers.remove(driver)
                except Exception as e:
                    print(f"[Shutdown][Thread-{threading.get_ident()}] Error quitting tracked active driver: {e}")
            self._active_drivers.clear()

        print("URLResolver shutdown complete.")

    # Context Manager Protocol
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

# Example Usage (can be run independently to test resolve_urls.py)
if __name__ == "__main__":
    # Use as context manager for automatic cleanup
    # Test with a small pool size for observation
    with URLResolver(selenium_pool_size=2, timeout=10) as resolver: 
        test_urls = [
            "http://bit.ly/2OFzCyF", # Simple redirect (requests should handle)
            "https://www.google.com", # No redirect
            "http://httpbin.org/delay/12", # Slow loading (should timeout requests, maybe selenium too)
            # A complex redirect URL that might need Selenium
            "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AWQVqAK0G0oK4WSBp8zfKQ2MDR-_Vu9cugNR9r3rGSD-1J6TbKgLvDr3O72dOhi54oghRjkrfjfHxHzJ5NdkPJRSe2IKALPAttjnjtwWlHrdajpoPbPLZrMAXZW4IhcVgQ==",
            "invalid-url-schema", # Malformed
            "http://a-made-up-domain-that-does-not-exist-12345.com", # Should fail requests
            "https://httpbin.org/redirect/3", # Requests should handle this
            "https://httpbin.org/status/404",
            "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AWQVqAJ_wTPaPcChvdAdRvwzGNM4VdRxLoVaP4QW2prxSxCXo09llY_dt8GbnJtrAooBIes_EPONzjvNQsX74n4fVMEuWxZcempKezZyUgHsPmRhlTtkGG4ACcMwi-SLf1QKWfhbDImsoos=",
            # Not found (requests handles)
            # Add a URL that might specifically benefit from Selenium (e.g., JS redirect)
            # For example, create a local HTML file:
            # test_js_redirect.html:
            # <html><head><script>window.location.href = 'https://www.example.com';</script></head><body>Redirecting...</body></html>
            # "file:///path/to/your/test_js_redirect.html" # (Update path)
        ]

        def worker(url_to_resolve):
            print(f"\n[Worker {threading.get_ident()}] Resolving: {url_to_resolve}")
            start_time = time.time()
            final_url_resolved = resolver.resolve(url_to_resolve)
            end_time = time.time()
            print(f"[Worker {threading.get_ident()}] Original: {url_to_resolve} -> Resolved: {final_url_resolved}")
            print(f"[Worker {threading.get_ident()}] Time taken: {end_time - start_time:.2f} seconds")
            return final_url_resolved

        # Simulate concurrent calls using a ThreadPoolExecutor
        from concurrent.futures import ThreadPoolExecutor
        
        # Test with more URLs than pool size to see pooling in action
        extended_test_urls = test_urls * 2 

        with ThreadPoolExecutor(max_workers=4) as executor: # More workers than selenium pool size
             futures = [executor.submit(worker, test_url) for test_url in extended_test_urls]
             for future in futures:
                 future.result() # Wait for all to complete and catch exceptions

    print("\nURLResolver closed (automatically by 'with' statement). All Selenium drivers should be quit.")
