"""Application icon: rounded accent square with a prompt glyph (``>_``).

PNGs are pre-rendered (RGBA) so startup does no drawing work.
"""

import tkinter as tk
from typing import List

ICON_PNG_B64 = {
    16: (
        "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAABQ0lEQVR42qXTQUsCQRgG4O9qSBARhGFFhRSbEv2M"
        "TntNiiAIIrOCQqg0qezQL+hWP8E6d1ZWJDcSA9lFSzK0wiCTssvbzMLGtFjIOvDA8L3fO7chYscbq8m+WE31Hb2i"
        "LWyXd3iXpP1nWTp4gS2sSxPRqsrAJpU84Ud0gsa2H2CSImWcJerwRcsQ5/+hkdA9TOM7JaSLn4bJSAli9hca2ixA"
        "5A3fQa9+IV34wGioCGtuRe4NDVbTe0X2SBMXmTpa5SJyreVhNbWrQ6s0cX71hla5iPoDtxB5tvJGOaU3MBD8nbVC"
        "fctZmNzBHBRWVLQGhtdzxuwwXkEi/27gd3Gfo96la5hcKzc4uXzC4Gr2ZzZzrCFwWjLwu7jPUc9iBp2g7oW0ysAm"
        "lZzzKdk5p8AW1jV+ZJc/KTv8SdUxm0Bb2C7v8O43JRhq6TSa/BEAAAAASUVORK5CYII="
    ),
    32: (
        "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAACRklEQVR42sXXWU8TURQH8PMqiI7GLahxi4JAicu7"
        "jPrmGt9cEDUajRp1EBFto0IRoyFK1Ac/gNsX8CNoBaKOGpCWAjZa2lKQkRhRE8jfexG6OcudBjo3+WUyc8+5//Mw"
        "L5coZZU3aRKjMCqDaaZOni2R3nI1Dsuum8Magxmm8ay08DLvkFzm/YbcGvo3REn9oFTaMKgxyDGNZ9P6G3GlpD4O"
        "J/BsKr4eUxk4RKWia1E4idZ5InASrXWHYWbPwwHIzTFY1WWL1lz5CiMVdyLga+TXOHY/iMGsNlu0uu4LjGy53Y+R"
        "0fHEELvuR2FWnw1aVRuCmZ0tkeQQ7MnfrXrsoJWXPsPK/kdRTC0+xI57/RDpE0EranohouZ5PG0IlycE0V4ztLy6"
        "B6IuPhtIDNEZ/oNSdx/s9OuhZUoQdlQ/jSWG8AVHYbc/Ey09H4AdmQPY7c9Ehef8EKU8Sf6MHeHfKL7cDTv9emjJ"
        "2S6IuPA4kvITjqGoNgDRXjO0+EwnrOxrCSXCv7Pw7bd6IdInghad7oCZbU09E6FT4fw9dX+zJ4DmF3FdfM/qfFp4"
        "6iOMbHL7k+E/x7C1Mfhfzd67fTBafM/sfI4WnPwAIxuvdiXCZW+3bg3//jLwQ5dRTyqaf+I9zFQ0+LGh7hOs6rJF"
        "846/g5NIOvYWTqK5R9+oDByi0pwj7UpBVTucwLOpoKpNmn24TWOQYxrPnrgd5Ve2yvmVr5Fbren3w7xDPjnvoE9j"
        "MMM0nqV7Q5514JXEKIzKYJqpk2enXc//AkfWoInKa37dAAAAAElFTkSuQmCC"
    ),
    48: (
        "iVBORw0KGgoAAAANSUhEUgAAADAAAAAwCAYAAABXAvmHAAADF0lEQVR42tXayU8TURwH8N+RVYuKigtWVBSK0H/B"
        "RKMHo8aLsrnvClYBAXc2o0IMXozxUvUiiJ48atJLpWyKC7ixQwGhhVfA7SD5+R5bLJ2WeTMD6XvJp5NJ5vd731/T"
        "Q5M3AF5WfBHRUybKklDkIgk3XDin6J5s74kMepC7NhYO6uILB820CP0KzcSy+Q5fMGCkDxEK/RRhGSXDx+UPGOMK"
        "BgiFfo6wrG7hDXlOnSHfSSgUBGGZpwaIzXOYDXkOFAnLPB7+er+eQkHpIeZan4lCQZlgw9XvFgoFZYH1V3oJhYIi"
        "EH25B0UG0Ze6UWSw7mI3igzW5tqRh9k6gkO/R8euvLWzAdbkdKFcSQ/68f/1vO4H8tTPBojK7kS5tt/txenLbB1G"
        "nh5ag6gLHcij9KXLY4isp07k7aMVWJ3Vjrye1Y54DJFZ7kQlvdQCfWYbKlEhNUSZA5X2UwpWZbSiUlJDZNAh1PTk"
        "BZHnW1CNipphjyH23OtBtX3lgshzzahWo/2P2wBDv0ZxW0kXatF7JrDS1IRqGXJbJYfYWtyJWvT3BVac/YZaiM1p"
        "wYZpQ7B7rfp7A8vphxZicpolB9CqvzewLP0rqhWT3eQRnv2EttxqRy36+wIRaV9QLanwm2+2oRa9ZwIRZz6jGuVV"
        "nn8tdpd2oNq+csHS059QqTKbZ/j0x92opicvWHKqEZUosxHJ8Er7KQWLTzYgL6nwaY/sXp/fdadNFiVZIPzER+Rx"
        "+0WfZ/iHdp81chdvFgbCj39AuTYVNHlsev+VY8Y62QNwZJkEi469R7l2lrS4bfikclBWndzFk2USLDz6Dnmwb9z1"
        "8+/YVW7NjuJmWXizMLDgSD2KDMIO16PIIOzQWxQZ6A6+IRQKisD8A3UWCgVlgXn7a00UCsoEoftq9BQKavwAPDS1"
        "2hySWo0iYZmnTilDUqt0ISlVhEJBEJbZ7aw4OMVmDE62EQr9HGFZJU/rg5JtxqCkSkKhnyIso8/3JehDusCkSnNg"
        "4mv0KzQTyyb7rRVapKdMlCUg0UoC9lpxTtE92d4TGby+bvMP01qZaSfMHp4AAAAASUVORK5CYII="
    ),
    64: (
        "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAEIElEQVR42uXb729TVRgH8Ocljg2LIqKgdGwD+bni"
        "P2ATMMJ/IMIQh4LCYF0BQWCDboBOxRe+NUYTFVFJrkFfkvQNGxsTr7itA2Fc1q7d5gYd/tiigXx9bs2Ik96uveec"
        "Bnpu8lmapn2e8/0mzV4doiyeFUeT3sqjyUDlsVGDWQz3KSt1Rj6rfWYSfXiIn4UZHlD22f05B19+5KaHGQwFws7i"
        "yS580w3f8qabJkOBMe1sGcMv4w+wJEOBsrOlL2Fp44hnWeOIyVDgTDvrvQWEho2loRHoYdiYFH7J4WH/ktAwtMKZ"
        "/1PAr2EGzYRT4RcfGvIyaMpLixuGAgyaCtAzDYMGg6YMWlQ/YDFoyqJFB/mFxmjhwQR0RgsPxKEzqtgfh86o/K1+"
        "iPC/O4APz/yGI9+P4tnGBETn5RsXEINbz3H4W+N3MPFEEn9jZSgOkZn5RmX7YnCr6bsk/v+kSjjcD5G5+URle6Nw"
        "a8/XN5DusUvw2SUIzM4XWrC3DyIi8b/Sl8Dv+w7FIDpfNSp9sw8iKhui6HYooa13HKLzVaPSPdchKlMJpzp+h4wd"
        "qpB3twUZVtT3OZbwDZcga49sNH/3Nciy9oM4bo3dcSxB5i5ZaP4ufiHR2uP9mUuQvE8UPR3shWxrjsccSwh9OwIV"
        "O93iAq5ChTXvO5cQ/HIIqvbmip6quwpVXngvCqcneGIIKndni+YFrkCluhODjiVs/jgB1funQvNqf4FqdV+kL6H1"
        "yhjysT8Tmst/VMtUQD72Z0Jzd16GSoHPBxx/AtUfxaF6/1ToyR2XoMrzzdcdw9vFqNydLXqi5hJUWP2O5fhvsPaz"
        "BFTtzRUX0APZVr99zTF8/alBqNjpFs3ZHoFMq1Lhb6cNf/LcKGTvE0VztvELSVYd680QPgmZu2Shx7d1Q4aKXT3o"
        "io07hpe1Rzaa/UYXRFUEe9CZIbyMHarQ7Nc7IaI8GHEM33L5j6xm2J/L9cl29lTosa2dEOEU3n6/vC6S1Qy3BYie"
        "3Uaztv4Mt2o+jaUPHx1HWaA76zlnXRRgf0fk7BNo1paLcOvAV/E04cc4fFdOc1wXIHD2CfToaxfh1sp9EYz+eXtS"
        "+AW1XTnPqfkkiubTgzmxvyNy9glcwE8Q4eMSmk8PYP/JfpTu7ITovHyjR141oTOaudmEzmhm9Y/QGXmqL0Bn5Hnl"
        "gsWgKYse3vSDwaApg2Zs6ggwaCpAM17u8DJo6t+bZSUbz4cZNBO+e1+gZGO7v6SqHVrhzJNujRRXtRvFVW3QQ7tx"
        "z52h4g1tnukb2kyGAmfaWdPeHJu+/pyPJRkKlJ0t893BIv5A0fpWk6HAmEVThb9bwkutHmYwFAg7iyfnO8QPrWvx"
        "szDDA8o+u1/4FjkP8U5b1xKY9uJZg1kM9ykrdUY+q33mbLL9A3I3TlLIDlEbAAAAAElFTkSuQmCC"
    ),
    128: (
        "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"
    ),
}


def load_icons(root: tk.Misc) -> List[tk.PhotoImage]:
    """PhotoImages for every size, largest first (keep a reference to them)."""
    return [tk.PhotoImage(master=root, data=ICON_PNG_B64[s]) for s in sorted(ICON_PNG_B64, reverse=True)]


def install_app_icon(root: tk.Tk) -> List[tk.PhotoImage]:
    """Set the window/taskbar icon on ``root`` (and every future toplevel)."""
    icons = load_icons(root)
    root.iconphoto(True, *icons)
    root._idlenext_icons = icons  # PhotoImages must outlive the call
    return icons
