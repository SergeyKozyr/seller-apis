import io
import logging.config
import os
import re
import zipfile
from environs import Env

import pandas as pd
import requests

logger = logging.getLogger(__file__)


def get_product_list(last_id, client_id, seller_token):
    """Получает список товаров магазина Ozon.

    Используется курсорная пагинация по id последнего товара на странице.

    Args:
        last_id (str): Последний ID, с которого продолжить загрузку товаров.
        client_id (str): Идентификатор клиента Ozon.
        seller_token (str): API ключ продавца.

    Returns:
        dict: Словарь с данными по товарам.

    Raises:
        requests.exceptions.HTTPError

    Examples:
        >>> get_product_list("", "12345", "abcde")  # Вернет словарь с товарами

        >>> get_product_list("", None, "abcde")
        Traceback (most recent call last):
            ...
        requests.exceptions.HTTPError
    """

    url = "https://api-seller.ozon.ru/v2/product/list"
    headers = {
        "Client-Id": client_id,
        "Api-Key": seller_token,
    }
    payload = {
        "filter": {
            "visibility": "ALL",
        },
        "last_id": last_id,
        "limit": 1000,
    }
    response = requests.post(url, json=payload, headers=headers)
    response.raise_for_status()
    response_object = response.json()
    return response_object.get("result")


def get_offer_ids(client_id, seller_token):
    """Получает список артикулов (offer_id) всех товаров продавца.

    Args:
        client_id (str): Идентификатор клиента Ozon.
        seller_token (str): Токен доступа продавца.

    Returns:
        list: Список артикулов товаров.

    Examples:
        >>> get_offer_ids("12345", "abcde")
        ['001', '002', '003']

        >>> get_offer_ids("", "")
        Traceback (most recent call last):
            ...
        requests.exceptions.HTTPError
    """

    last_id = ""
    product_list = []
    while True:
        some_prod = get_product_list(last_id, client_id, seller_token)
        product_list.extend(some_prod.get("items"))
        total = some_prod.get("total")
        last_id = some_prod.get("last_id")
        if total == len(product_list):
            break
    offer_ids = []
    for product in product_list:
        offer_ids.append(product.get("offer_id"))
    return offer_ids


def update_price(prices: list, client_id, seller_token):
    """Обновляет цены на товары в Ozon.

    Args:
        prices (list): Список словарей с ценами.
        client_id (str): Идентификатор клиента Ozon.
        seller_token (str): Токен доступа продавца.

    Returns:
        dict: Ответ от API Ozon.

    Examples:
        >>> update_price([{'offer_id': '123', 'price': '999'}], "id", "token")
        {'result': 'success'}

        >>> update_price("invalid", "id", "token")
        Traceback (most recent call last):
            ...
        TypeError
    """

    url = "https://api-seller.ozon.ru/v1/product/import/prices"
    headers = {
        "Client-Id": client_id,
        "Api-Key": seller_token,
    }
    payload = {"prices": prices}
    response = requests.post(url, json=payload, headers=headers)
    response.raise_for_status()
    return response.json()


def update_stocks(stocks: list, client_id, seller_token):
    """Обновляет количество остатков товаров в Ozon.

    Args:
        stocks (list): Список словарей с остатками.
        client_id (str): Идентификатор клиента Ozon.
        seller_token (str): Токен доступа продавца.

    Returns:
        dict: Ответ от API Ozon.

    Raises:
        requests.exceptions.HTTPError

    Examples:
        >>> update_stocks([{'offer_id': '123', 'stock': 5}], "id", "token")
        {'result': 'success'}

        >>> update_stocks("invalid", "id", "token")
        Traceback (most recent call last):
            ...
        TypeError
    """

    url = "https://api-seller.ozon.ru/v1/product/import/stocks"
    headers = {
        "Client-Id": client_id,
        "Api-Key": seller_token,
    }
    payload = {"stocks": stocks}
    response = requests.post(url, json=payload, headers=headers)
    response.raise_for_status()
    return response.json()


def download_stock():
    """Загружает данные по остаткам часов с сайта Casio.

    Returns:
        list: Список остатков товаров.

    Raises:
        requests.exceptions.HTTPError

    Examples:
        >>> remnants = download_stock()
        >>> remnants[0]['Код']
        '12345'

    """

    # Скачать остатки с сайта
    casio_url = "https://timeworld.ru/upload/files/ostatki.zip"
    session = requests.Session()
    response = session.get(casio_url)
    response.raise_for_status()
    with response, zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        archive.extractall(".")
    # Создаем список остатков часов:
    excel_file = "ostatki.xls"
    watch_remnants = pd.read_excel(
        io=excel_file,
        na_values=None,
        keep_default_na=False,
        header=17,
    ).to_dict(orient="records")
    os.remove("./ostatki.xls")  # Удалить файл
    return watch_remnants


def create_stocks(watch_remnants, offer_ids):
    """Создает список остатков по артикулу на основе загруженных данных.

    Args:
        watch_remnants (list): Список остатков из Excel-файла.
        offer_ids (list): Список артикулов, загруженных в Ozon.

    Returns:
        list: Список остатков для загрузки в Ozon.

    Examples:
        >>> create_stocks([{'Код': '123', 'Количество': '>10'}], ['123'])
        [{'offer_id': '123', 'stock': 100}]

        >>> create_stocks(None, None)
        Traceback (most recent call last):
            ...
        TypeError
    """

    # Уберем то, что не загружено в seller
    stocks = []
    for watch in watch_remnants:
        if str(watch.get("Код")) in offer_ids:
            count = str(watch.get("Количество"))
            if count == ">10":
                stock = 100
            elif count == "1":
                stock = 0
            else:
                stock = int(watch.get("Количество"))
            stocks.append({"offer_id": str(watch.get("Код")), "stock": stock})
            offer_ids.remove(str(watch.get("Код")))
    # Добавим недостающее из загруженного:
    for offer_id in offer_ids:
        stocks.append({"offer_id": offer_id, "stock": 0})
    return stocks


def create_prices(watch_remnants, offer_ids):
    """Создает список цен на товары по артикулу.

    Args:
        watch_remnants (list): Остатки и цены из Excel-файла.
        offer_ids (list): Список артикулов для обновления.

    Returns:
        list: Список словарей с ценами для API Ozon.

    Examples:
        >>> create_prices([{'Код': '123', 'Цена': "5'990.00 руб."}], ['123'])
        [{'offer_id': '123', 'price': '5990', ...}]

        >>> create_prices(None, None)
        Traceback (most recent call last):
            ...
        TypeError
    """

    prices = []
    for watch in watch_remnants:
        if str(watch.get("Код")) in offer_ids:
            price = {
                "auto_action_enabled": "UNKNOWN",
                "currency_code": "RUB",
                "offer_id": str(watch.get("Код")),
                "old_price": "0",
                "price": price_conversion(watch.get("Цена")),
            }
            prices.append(price)
    return prices


def price_conversion(price: str) -> str:
    """Преобразует строку с ценой.

    Извлекает количество рублей, без копеек, разделителей, валюты.

    Args:
        price (str): Строка с ценой для преобразования.

    Returns:
        str: Строка, содержащая только количество рублей.

    Examples:
        >>> price_conversion("5'990.00 руб.")
        '5990'

        >>> price_conversion(5900.00)
        Traceback (most recent call last):
            ...
        AttributeError: 'float' object has no attribute 'split'
    """

    return re.sub("[^0-9]", "", price.split(".")[0])


def divide(lst: list, n: int):
    """Разбивает список на подсписки длиной не более n элементов.

    Args:
        lst (list): Исходный список.
        n (int): Размер каждого блока.

    Returns:
        generator: Генератор подсписков.

    Examples:
        >>> list(divide([1, 2, 3, 4], 2))
        [[1, 2], [3, 4]]

        >>> list(divide({'key1': 'value1', 'key_2': 'value2'}, 2))
        Traceback (most recent call last):
            ...
        TypeError
    """

    for i in range(0, len(lst), n):
        yield lst[i : i + n]


def upload_prices(watch_remnants, client_id, seller_token):
    """Загружает цены товаров в Ozon.

    Args:
        watch_remnants (list): Список данных по товарам.
        client_id (str): Идентификатор клиента.
        seller_token (str): Токен продавца.

    Returns:
        list: Список загруженных цен.
    """

    offer_ids = get_offer_ids(client_id, seller_token)
    prices = create_prices(watch_remnants, offer_ids)
    for some_price in list(divide(prices, 1000)):
        update_price(some_price, client_id, seller_token)
    return prices


def upload_stocks(watch_remnants, client_id, seller_token):
    """Загружает остатки товаров в Ozon.

    Args:
        watch_remnants (list): Список остатков товаров.
        client_id (str): Идентификатор клиента.
        seller_token (str): Токен продавца.

    Returns:
        tuple: Кортеж из списков (ненулевые остатки, все остатки).
    """

    offer_ids = get_offer_ids(client_id, seller_token)
    stocks = create_stocks(watch_remnants, offer_ids)
    for some_stock in list(divide(stocks, 100)):
        update_stocks(some_stock, client_id, seller_token)
    not_empty = list(filter(lambda stock: (stock.get("stock") != 0), stocks))
    return not_empty, stocks


def main():
    """Загружает остатки с сайта Casio и обновляет данные в магазине Ozon."""

    env = Env()
    seller_token = env.str("SELLER_TOKEN")
    client_id = env.str("CLIENT_ID")
    try:
        offer_ids = get_offer_ids(client_id, seller_token)
        watch_remnants = download_stock()
        # Обновить остатки
        stocks = create_stocks(watch_remnants, offer_ids)
        for some_stock in list(divide(stocks, 100)):
            update_stocks(some_stock, client_id, seller_token)
        # Поменять цены
        prices = create_prices(watch_remnants, offer_ids)
        for some_price in list(divide(prices, 900)):
            update_price(some_price, client_id, seller_token)
    except requests.exceptions.ReadTimeout:
        print("Превышено время ожидания...")
    except requests.exceptions.ConnectionError as error:
        print(error, "Ошибка соединения")
    except Exception as error:
        print(error, "ERROR_2")


if __name__ == "__main__":
    main()
