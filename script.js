document.addEventListener('DOMContentLoaded', () => {
    lucide.createIcons();

    const investmentLink = document.querySelector('a[href="#investimento"]');
    if (investmentLink) {
        investmentLink.addEventListener('click', function(e) {
            e.preventDefault();
            document.querySelector('#investimento').scrollIntoView({
                behavior: 'smooth'
            });
        });
    }
});
