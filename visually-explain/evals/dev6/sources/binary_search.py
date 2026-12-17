def binary_search(items, target):
    """Return the index of target in the sorted list items, or -1 if it is not there."""
    low, high = 0, len(items) - 1
    while low <= high:
        middle = (low + high) // 2
        if items[middle] == target:
            return middle
        if items[middle] < target:
            low = middle + 1
        else:
            high = middle - 1
    return -1


print(binary_search([2, 5, 8, 12, 16, 23, 38, 56, 72, 91], 23))  # 5
